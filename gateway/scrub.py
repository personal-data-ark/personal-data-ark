"""What record text holds that a caller may not see: people, personal places, contact details,
credentials and numbers. No model: generic rules and the people the store knows. Where a rule
cannot tell a secret from an ordinary word, it removes (DR-28 lists what that takes away).

- **Text is normalised first** (every level): NFKC, and format characters (zero-width, bidi marks,
  soft hyphens, fillers) taken out, so `Bri\\u200bony` is `Briony`. Matching also reads the text
  folded: look-alike letters (Cyrillic and Greek ones shaped like Latin letters) as the Latin
  letter, accents and other combining marks off (`Łukaszewski` is `Lukaszewski`), every digit as
  0-9, and case ignored.
- **Credentials** (PDA-16, every level): after a credential word (`password`, `passcode`, `pass`,
  `pw`, `pwd`, `secret`, `token`, `pin`, `2fa`, `otp`, `code`, and the same in a few other
  languages), with or without a separator (`:`, `=`, `-`, `->`, `is`, none), the rest of the
  clause is `[removed]`; only a short list of plainly non-secret next words keeps it ("password
  was changed", "the code expires", "pin the photos"). A number of four digits or more followed in
  the same clause by such a word (`482913 is your code`, `Use 482913 to sign in`) goes too, and
  strings shaped like keys (known key prefixes, JWTs, long mixed runs).
- **Free text below full is never read against the store** (DR-96, the user's decision of
  2026-11-17, "item 6"): every field a person writes in words (a subject, an event's summary and
  place, an errand's title, any record's words), whoever wrote it, goes through one path
  (`Scrubber.words`, which is `Scrubber.outsider`, DR-75's rule): capitalised words outside `COMMON`
  `[a person]`, contact details owned by no one. Placeholders that link to the store's people
  (`Person A`) come only from structured fields (`Scrubber.who`: a message's sender and
  recipients, an event's organiser and attendees, as the importer resolved them into addresses).
  Which records are the user's own (DR-86 to DR-88: mail the sent folder holds, events of a
  calendar the settings mark as the user's own, mail from someone the user wrote to that no list
  sent) still decides how those structured fields are shown (an invite's people counted), as
  defence in depth; it decides nothing for free text any more.
- **The people directory**: everyone the store's own side holds (DR-75: the user's sent mail, mail
  from the people the user wrote to or invited, the user's events), keyed by address: mail senders and
  recipients (with the names their headers give) and calendar organisers and attendees; a name only an
  outsider's record gives is no one's (`[a name]`); a name is
  also read from an address's local part (`first.last@`). Every part of a name of two letters or
  more counts, however the data capitalises it, and an apostrophe name (`O'Brennagh`) is one part
  in any spelling (`OBrennagh`, `O Brennagh`). The user's own addresses (what they sent from) are
  the user. An address whose local part is a role (`billing@`, `orders@`...) is an organisation,
  and its display name's parts count as names too (a sender's name is never trusted not to be a
  person's), except the words of a label the user wrote for a named organisation and a few
  generic company words. Street names the store's own words give with a house number are known
  places, found again without one.
- **The store-aware scrubbing** (`Scrubber.text`), never for a record's free text below full since
  DR-96: the worded path's answer, with a directory of exactly the people its reads at full showed
  (`Directory.of_shown`, DR-39), and a named organisation's label. In this order: a link becomes
  `[link]` (or, where it carries an
  address, that address's contact placeholder); an email address (also `name @ example.org`,
  `name at example.org`, `name(at)example(dot)org`, percent-encoded) `[email of Person A]`,
  labelled by the address's own owner (`[email of someone]` for an address the store does not
  know); a street address (number before or after the street, any case, `Rue des Lilas` whole), a
  flat, a known street, a street named without a number (capitalised words before a street-type
  word: `Saltmarsh Lane`, DR-62) or a postcode `[address of Person A]` in a person's record, else a
  place placeholder (`Place A`); a phone number `[phone of Person A]` (a second one in the same answer
  `[phone 2 of Person A]`); any other run of four digits or more, or digit groups of seven or more
  in all, `[number]` (a year standing alone, a time and a date stay); a person's name its person
  placeholder, the user's "the user", and a name several people share (or an organisation's)
  `[a name]`. An organisation is `Organisation A`, unless the user named its domain as safe to
  name with a label (`gateway.named_organisations`): then that label, scrubbed, and never the
  sender's display name.
"""

from __future__ import annotations

import functools
import html
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from email.utils import getaddresses, parseaddr
from urllib.parse import unquote

from gateway.placeholders import Session
from sources.mail_imap.bronze import read_sender

REMOVED = "[removed]"
NUMBER = "[number]"
LINK_SHOWN = "[link]"
SHARED_NAME = "[a name]"
A_PERSON = "[a person]"         # a capitalised word of an outsider's text (DR-75), as the worded path's
USER = "the user"
SOMEONE = "someone"
# A contact detail no one in particular owns (in free text below full, and an unknown one on the worded
# path): the fixed word of its kind, with no number, so no two details ever compare (DR-100).
CONTACT_WORDS = {"email": "[an email]", "phone": "[a phone]", "address": "[an address]"}
# Free text shaped like a placeholder or a mark the gateway writes ("Person B", "Organisation A",
# "[email of Person B]", "the user"): below full it is `[a person]`, never read as one the gateway gave
# (DR-102). A kind written apart from its letters in any case ("PERSON B", "person-B"), or joined to
# them in its own capitals ("PersonB"); a bracketed mark of a person, a name, a place, an organisation
# or a contact detail; and "the user".
_PLACEHOLDER_SHAPED = re.compile(
    r"\b(?:(?i:person|place|organi[sz]ation)[\s_.\-:#]+[A-Z]{1,3}|(?:Person|Place|Organi[sz]ation)[A-Z]{1,3})"
    r"(?![A-Za-z])"
    r"|\[\s*(?i:(?:(?:an?|the)\s+)?(?:email|phone|address|contact\s+detail|person|name|place|organi[sz]ation)"
    r"(?:\s+\d+)?(?:\s+of\s+[^\[\]]{1,40}|\s*[^\[\]]{0,40}?[\U000F0000-\U000FFFFD][^\[\]]{0,40})?)\s*\]"
    r"|\b(?i:the\s+user)\b")
# A detail `Scrubber.outsider` set aside while later passes run (a contact detail's mark, a date): a
# private-use character standing for it, which no record can hold (`without_private`).
_SET_ASIDE = re.compile("[\U000F0000-\U000FFFFD]")
# The head of a bracket shaped like a mark, whatever follows it (DR-117).
_SHAPE_HEAD = re.compile(r"\s*(?i:(?:(?:an?|the)\s+)?(?:email|phone|address|contact\s+detail|person|name|place"
                         r"|organi[sz]ation))(?![A-Za-z])")
_INNERMOST = re.compile(r"\[([^\[\]]*)\]")
# While `_unshape` reads brackets: `[a person]`, and a bracket it keeps, as plane-16 characters no
# record holds (`without_private`), so a kept bracket never stops its parent being read.
_STAND, _OPEN, _CLOSE = "\U0010fffd", "\U0010fffb", "\U0010fffc"
_DEEPEST = 16
_ONLY_MARKS = re.compile(rf"[\s{_STAND}\U000F0000-\U000FFFFD.,;:/|\-–—]*")


def _unshape(text: str) -> str:
    """No set-aside detail is left inside a bracket shaped like a mark or placeholder, whatever its
    length or nesting (DR-105, DR-117). Innermost brackets first: one that holds nothing but set-aside
    details (and `[a person]`) is its content alone (`[jo@x.example]` is `[an email]`); one shaped like
    a mark (`[email ...`, `[the person ...`, `[name of ...`) that holds a set-aside detail anywhere,
    nested brackets too, is `[a person]` followed by each detail it holds, once; any other is kept as
    it is. Each detail is moved, never dropped or copied."""
    def one(m: re.Match) -> str:
        inner = m.group(1)
        details = _SET_ASIDE.findall(inner)
        if (details or _STAND in inner) and _ONLY_MARKS.fullmatch(inner):
            return inner.strip()
        if details and _SHAPE_HEAD.match(inner):
            return _STAND + "".join(" " + c for c in details)
        return _OPEN + inner + _CLOSE
    text = text.replace(A_PERSON, _STAND)
    depth = deepest = 0
    for ch in text:
        depth = depth + 1 if ch == "[" else max(0, depth - 1) if ch == "]" else depth
        deepest = max(deepest, depth)
    if deepest > _DEEPEST:
        # brackets nested deeper than any mark: none is read as one (each pass above is linear)
        text = text.replace("[", "(").replace("]", ")")
    while True:
        text, n = _INNERMOST.subn(one, text)
        if not n:
            break
    return text.replace(_OPEN, "[").replace(_CLOSE, "]").replace(_STAND, A_PERSON)

# --- normalising and folding --------------------------------------------------------------------------

# Invisible letters that are not format characters (Unicode Cf) but show nothing: fillers, the
# braille blank, the combining grapheme joiner.
_INVISIBLE = frozenset("\u115f\u1160\u3164\uffa0\u2800\u034f")


# Every character str.splitlines() breaks a line at, "\r\n" first: a reader may split on any of them.
_LINE_BREAKS = re.compile("\r\n|[\n\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029]")


def plain_lines(text: str | None) -> str:
    """The text with every line break one "\\n", so a line is a line to every reader (a marker or
    footer line is found however the lines were broken)."""
    return _LINE_BREAKS.sub("\n", text or "")


# Private use (the scrubber's own plane-15 marks, the worded path's plane-16 ones, the BMP's U+E000 to
# U+F8FF), noncharacters and unassigned code points, lone surrogates: nothing a reader needs, and a
# record or an answer holding one must neither split a name ("Otti\ue000lie") nor stand for a mark.
_PRIVATE_CATEGORIES = frozenset(("Co", "Cn", "Cs"))
# Variation selectors choose a glyph and nothing else: one inside a name splits it as well.
_SELECTORS = frozenset([chr(c) for c in range(0xFE00, 0xFE10)] + [chr(c) for c in range(0xE0100, 0xE01F0)])


def without_private(text: str | None, keep_marks: bool = False) -> str:
    """The text without private-use characters, noncharacters, unassigned code points or surrogates:
    a word they split is joined again (R1, M1). `keep_marks`: the worded path's own marks (plane 16,
    set by gateway.ask on an answer it has already cleaned) stay."""
    text = text or ""
    if text.isascii():
        return text
    return "".join(ch for ch in text
                   if (unicodedata.category(ch) not in _PRIVATE_CATEGORIES and ch not in _SELECTORS)
                   or (keep_marks and "\U00100000" <= ch <= "\U0010fffd"))


def normalise(text: str | None) -> str:
    """NFKC, without format characters (zero-width, bidi marks, soft hyphens) or invisible fillers."""
    text = unicodedata.normalize("NFKC", text or "")
    return "".join(ch for ch in text if unicodedata.category(ch) != "Cf" and ch not in _INVISIBLE)


# Letters drawn like Latin ones, and Latin letters whose stroke is no combining mark, read as the
# plain Latin letter for matching.
_LOOK_ALIKES = {
    # Cyrillic
    "а": "a", "в": "b", "е": "e", "к": "k", "м": "m", "н": "h", "о": "o", "р": "p", "с": "c", "т": "t",
    "у": "y", "х": "x", "і": "i", "ј": "j", "ѕ": "s", "һ": "h", "ԁ": "d", "ӏ": "l", "ԛ": "q", "ԝ": "w",
    "ү": "y", "ɡ": "g", "ї": "i", "ё": "e",
    "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H", "О": "O", "Р": "P", "С": "C", "Т": "T",
    "Х": "X", "І": "I", "Ј": "J", "Ѕ": "S", "Ү": "Y", "Ԛ": "Q", "Ԝ": "W", "Ӏ": "I", "Ї": "I", "Ё": "E",
    # Greek
    "α": "a", "ο": "o", "ρ": "p", "ι": "i", "κ": "k", "ν": "v", "υ": "u", "χ": "x", "ε": "e",
    "Α": "A", "Β": "B", "Ε": "E", "Ζ": "Z", "Η": "H", "Ι": "I", "Κ": "K", "Μ": "M", "Ν": "N", "Ο": "O",
    "Ρ": "P", "Τ": "T", "Υ": "Y", "Χ": "X",
    # Latin letters with a stroke or without their dot
    "ı": "i", "ȷ": "j", "Ł": "L", "ł": "l", "Ø": "O", "ø": "o", "Đ": "D", "đ": "d", "Ħ": "H", "ħ": "h",
    "Ŀ": "L", "ŀ": "l", "Ŧ": "T", "ŧ": "t", "ƀ": "b", "ɨ": "i",
}


@functools.lru_cache(maxsize=16384)
def _fold_char(ch: str) -> str:
    """One character as matching reads it: one letter, or nothing for a combining mark."""
    if ch in _LOOK_ALIKES:
        return _LOOK_ALIKES[ch]
    if ch < "\x80":
        return ch
    category = unicodedata.category(ch)
    if category in ("Mn", "Me"):
        return ""
    if category == "Nd":
        return str(unicodedata.decimal(ch, 0))
    base = "".join(_LOOK_ALIKES.get(c, c) for c in unicodedata.normalize("NFD", ch)
                   if unicodedata.category(c) not in ("Mn", "Me"))
    return base if len(base) == 1 else ch


def fold(text: str) -> str:
    """The text as matching reads it: look-alike letters as Latin, accents off, digits as 0-9."""
    return "".join(_fold_char(c) for c in text)


def _folded(text: str) -> tuple[str, list[int], list[int]]:
    """The folded text, and for each of its characters where it starts and ends in `text`."""
    chars, starts, ends = [], [], []
    for i, ch in enumerate(text):
        for c in _fold_char(ch):
            chars.append(c)
            starts.append(i)
            ends.append(i + 1)
    return "".join(chars), starts, ends


def fold_key(text: str) -> str:
    """A name as a key: folded, case-folded, letters and digits alone ("Briony_Ashdown" -> "brionyashdown")."""
    return "".join(c for c in fold(normalise(text)).casefold() if c.isalnum())


# Characters drawn as a dash: every dash punctuation (Unicode Pd: hyphen, en and em dashes...),
# every character named a dash, hyphen or minus sign (the minus sign, the modifier letter minus, the
# heavy minus, the superscript and subscript minus...), the horizontal bar and line extension, the
# hyphen bullet, the prolonged sound mark, and every box-drawing stroke. Read by name, so a
# look-alike Unicode adds later is found the same way.
_DASH_NAME = re.compile(r"(?:^|[ -])(?:DASH|HYPHEN|HYPHEN-MINUS|MINUS|MINUS SIGN|HORIZONTAL BAR|HORIZONTAL LINE"
                        r"(?: EXTENSION)?|HORIZONTAL SCAN LINE-\d|HYPHEN BULLET|PROLONGED SOUND MARK|PARAGRAPHOS"
                        r"|STRAIGHTNESS|ONE EIGHTH BLOCK)$")
_NOT_DASH_NAME = re.compile(r"PLUS|CIRCLED|SQUARED|PARENTHESIZED|COMBINING|HYPHENATION")
# A dash drawn as two or three, or as a long line (the horizontal bar, the line extension, the
# straightness sign, the paragraphos): read as that many, so it is no list bullet.
_WIDE_DASHES = {"⸺": "--", "⸻": "---", "―": "--", "⎯": "--", "⏤": "--", "⸏": "--"}


@functools.lru_cache(maxsize=4096)
def _dash_like(ch: str) -> bool:
    if ch == "-" or unicodedata.category(ch) == "Pd" or "─" <= ch <= "╿":
        return True
    if ch < "\x80":
        return False
    name = unicodedata.name(ch, "")
    return bool(_DASH_NAME.search(name)) and not _NOT_DASH_NAME.search(name)


# Characters drawn as a colon: what NFKC leaves (the triangular and raised modifier colons, the
# ratio sign, the Armenian full stop, the Hebrew sof pasuq, the Ethiopic wordspace...), and every
# character whose name ends "COLON" but the colon sign (a currency).
_COLON_LIKE = frozenset("ːˑ˸∶։׃፡᛬⁚ꓽ꞉܃܄᠄︓︰")


@functools.lru_cache(maxsize=4096)
def _colon_like(ch: str) -> bool:
    if ch == ":" or ch in _COLON_LIKE:
        return True
    if ch < "\x80":
        return False
    name = unicodedata.name(ch, "")
    return name.endswith(" COLON") and "SEMICOLON" not in name


# Markup a reader may draw away: Markdown's quote, emphasis, heading, code, table and link marks.
_MARKUP = frozenset(">*_#`~|[]")
# HTML a reader may draw away: comments and tags (`<b>status</b>: ok` shows as `status: ok`).
_HTML = re.compile(r"<!--.*?(?:-->|$)|</?[A-Za-z][^<>]*>|<!\[CDATA\[|\]\]>", re.S)
# A Markdown backslash escape (`\-- pda --` shows as `-- pda --`).
_ESCAPE = re.compile(r"\\(?=[!-/:-@\[-`{-~])")
# One list bullet at a line's start ("- ", "+ ", "• ", "1. ", "2) "): taken off once, never more,
# so "- - - end of question - - -" still starts with a dash.
_BULLET = re.compile(r"^(?:[-+•‣◦∙·]|\d{1,3}[.)])\s+")


def skeleton(line: str) -> str:
    """A line as a reader sees its shape, to compare with the gateway's own markers and footer:
    HTML entities read and tags taken away, normalised and folded (no format characters, fillers or
    combining marks; look-alike letters as Latin), every dash-like stroke "-" and every colon-like
    sign ":", Markdown's marks and escapes off, spaces collapsed, at most one list bullet ("- ",
    "+ ", "1. ") taken off, lower case. One line: a caller splits on every line break first
    (`plain_lines`), as `marker_like` does."""
    text = normalise(_HTML.sub(" ", html.unescape(normalise(line))))
    text = _ESCAPE.sub("", fold(text))
    text = "".join(_WIDE_DASHES.get(ch) or ("-" if _dash_like(ch) else (":" if _colon_like(ch) else ch))
                   for ch in text)
    text = "".join(" " if ch in _MARKUP or ch.isspace() else ch for ch in text)
    text = " ".join(text.split())
    return _BULLET.sub("", text, count=1).casefold()


# The keys of the gateway's footer, as a skeleton reads them.
FOOTER_KEYS = re.compile(r"^(?:status|reason|contract|level|ticket|given at|given_at)\s*:")


def marker_like(text: str) -> bool:
    """Whether a line would pass for one of the gateway's own markers or footer lines however it is
    drawn. The text is split on every kind of line break first (a reader may break a line at "\\r",
    U+2028, U+0085...), and each piece is read by its skeleton: marker-like when it starts with a
    dash once a single list bullet is off ("- - - end -", "-- pda --"), when the whole line stands
    between dashes ("— pda —"), or when it starts with a footer key and a colon ("status: ok")."""
    for piece in plain_lines(text).split("\n"):
        shape = skeleton(piece)
        if shape.startswith("-") or FOOTER_KEYS.match(shape):
            return True
        whole = " ".join("".join(" " if c in _MARKUP or c.isspace() else ("-" if _dash_like(c) else c)
                                 for c in fold(normalise(piece))).split())
        if len(whole) > 2 and whole.startswith("-") and whole.endswith("-"):
            return True
    return False


class _Found:
    """A match over the folded text, read at its places in the text itself."""

    def __init__(self, m: re.Match, text: str, starts: list[int], ends: list[int]):
        self.m, self.text, self._starts, self._ends = m, text, starts, ends

    def start(self, group=0) -> int:
        s = self.m.start(group)
        if s < 0:
            return -1
        return self._starts[s] if s < len(self._starts) else len(self.text)

    def end(self, group=0) -> int:
        s, e = self.m.start(group), self.m.end(group)
        if e < 0:
            return -1
        if e == s:
            return self.start(group)
        end = self._ends[e - 1]
        while end < len(self.text) and _fold_char(self.text[end]) == "":   # its combining marks
            end += 1
        return end

    def group(self, group=0) -> str | None:
        s = self.start(group)
        return None if s < 0 else self.text[s:self.end(group)]

    def folded(self, group=0) -> str | None:
        return self.m.group(group)


def _sub(pattern: re.Pattern, text: str, repl) -> str:
    """`pattern.sub` matched over the folded text, replacing in the text itself: `repl(m, text)`
    reads the match's places (m.start(), m.start(group)) and groups in `text`."""
    folded, starts, ends = _folded(text)
    out, last = [], 0
    for m in pattern.finditer(folded):
        if m.end() == m.start():
            continue
        found = _Found(m, text, starts, ends)
        start, end = found.start(), found.end()
        if start < last:
            continue
        out.append(text[last:start])
        out.append(repl(found, text))
        last = end
    out.append(text[last:])
    return "".join(out)


def _digits(text: str) -> int:
    return sum(c.isdigit() for c in text)


# --- credentials ----------------------------------------------------------------------------------

# Words a secret follows whatever separates them ("pwd lantern", "code: 482913"), longest first.
_STRONG = (r"one[- ]?time\s+pass(?:word|code)|pass\s*phrase|passcode|passwort|password|passwd|pass|pwd|pw|"
           r"mot\s+de\s+passe|contrase[ñn]a|senha|kennwort|wachtwoord|"
           r"(?:bestätigungs|bestatigungs|sicherheits|anmelde|zugangs|verificatie|beveiligings|toegangs)?codes?|"
           r"c[óo]digo|codice|pin|otp|2fa|mfa|tan|token|secret")
# Words a secret follows only after a separator, or as a number ("login: hunter", "verification 4821").
_WEAK = (r"security\s+(?:answer|question)|secret\s+(?:answer|question)|memorable\s+(?:word|answer|information)|"
         r"maiden\s+name|combination|combo|verification|"
         r"(?:api|wi-?fi|wlan|access|private|licen[cs]e|product|network|door|alarm)?[\s_-]?key|login|log-in|sign-in")
_IS = r"(?:is|was|ist|est|es|lautet|era|war|are|sind)"
_SEP = (r"(?:(?P<sym>[ \t]*(?:[:=]|->|=>|→)\s*|[ \t]+[-–—]+\s*|[-–—]+[ \t]+|-(?=\d))"
        rf"|(?P<is>[ \t]+{_IS}\b[ \t]*:?[ \t]*)"
        r"|(?P<none>[ \t]+|[ \t]*\n\s*(?=\S*\d)))")
# The rest of a clause: up to ; ! ? ) ] a line break, or a full stop that ends a sentence.
_CLAUSE = r"(?:(?![;!?)\]\n]|\.(?=\s+(?-i:[A-Z])|\s*$)).)+"
# After a number, the words that make it a code ("482913 is your code", "Use 482913 to sign in").
_CODE_AFTER = (r"(?:\w*codes?|c[óo]digo|codice|pin|pass\w*|kennwort|otp|2fa|mfa|tan|token|sign[- ]?in|"
               r"log[- ]?in|login|verif\w*|authenti\w*|bestätig\w*)")
_NUM = r"(?:[a-z]{1,4}-)?\d(?:\d|[ \t.\-–—](?=\d)){3,14}"

CREDENTIAL = re.compile(
    rf"(?P<nf>(?<![\w-]){_NUM}(?![\w-]))(?=[^\n;!?]{{0,40}}?\b{_CODE_AFTER}\b)"
    rf"|(?P<k>\b(?:(?P<weak>{_WEAK})|(?P<strong>{_STRONG}))\b(?:['’]s\b)?){_SEP}(?=[^\s;!?)\]])(?P<v>{_CLAUSE})",
    re.IGNORECASE)
# Next words that say something about a credential rather than give it (after "is" or nothing).
_STATE = frozenset("""
    changed change changes changing reset resets resetting updated update updates expired expires expiring expiry
    expire required requires require requirement requirements needed needs need incorrect wrong invalid
    successfully manager managers policy policies recovery strength sent below above applies apply review
    reviews reminder hint protected protection enabled disabled setup settings generator lookup holder field
    request requested weak strong about due ready set too not confirmed""".split())
# Words that start a clause about something else (after nothing at all: "pin the photos").
_FUNCTION = frozenset("""
    the a an and or to of on in at by with without it this that these those you your our their his her its
    my if when here there please again has have had will would can could must should may might is are was
    were be been being do does did now then so as from into via up out""".split())
KEY_SHAPED = re.compile(
    r"\b(?:sk|pk|rk|ghp|gho|ghs|xox[abpr]|AKIA|ASIA|glpat|AIza)[-_A-Za-z0-9]{12,}\b"   # known key prefixes
    r"|\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"                   # a JWT
    r"|\b(?=[A-Za-z0-9+/_-]*\d)(?=[A-Za-z0-9+/_-]*[A-Za-z])[A-Za-z0-9+/_-]{32,}={0,2}")  # a long mixed run


def _credentials(text: str) -> tuple[str, int]:
    count = 0
    folded, starts, ends = _folded(text)
    out, last, at = [], 0, 0
    while (found := CREDENTIAL.search(folded, at)) is not None:
        m = _Found(found, text, starts, ends)
        if found.group("nf") is not None:
            at = found.end()
            if _digits(found.group("nf")) < 4:
                continue
            replaced = REMOVED
        else:
            value = m.group("v")
            if REMOVED[:-1] in text[m.start("v"):m.end("v") + 1]:
                at = found.end()        # taken out already (a second pass): the marker stays whole
                continue
            first = re.match(r"[^\W_]+", found.group("v").casefold())
            word = first.group(0) if first else ""
            sep = "sym" if found.group("sym") is not None else "is" if found.group("is") is not None else "none"
            if ((sep != "sym" and word in _STATE) or (sep == "none" and word in _FUNCTION)
                    or (sep == "none" and found.group("weak") is not None
                        and not any(c.isdigit() for c in value.split()[0]))):
                at = found.end("k")    # about a credential, not one: read on after the word
                continue
            at = found.end()
            kept = value.rstrip()
            replaced = text[m.start():m.start("v")] + REMOVED + value[len(kept):]
        count += 1
        out.append(text[last:m.start()])
        out.append(replaced)
        last = m.end()
    out.append(text[last:])
    out = "".join(out)

    def shaped(m: _Found, text: str) -> str:
        nonlocal count
        count += 1
        return REMOVED

    out = _sub(KEY_SHAPED, out, shaped)
    return out, count


def without_credentials(text: str | None) -> tuple[str | None, int]:
    """The text (normalised) with every credential taken out, and how many were."""
    if not text:
        return text, 0
    return _credentials(normalise(text))


# --- contact details, places and numbers --------------------------------------------------------------

_TLD = r"\.[a-z][a-z0-9-]*(?![\w-])"
EMAIL = re.compile(rf"(?i)(?<![\w.+-])[\w.+-]+[ \t]*@[ \t]*[\w-]+(?:\.[\w-]+)*{_TLD}")
# "name(at)example.org", "name [at] example [dot] org", "name at example dot org", "name at example.org"
_AT = (r"(?:\s*[(\[{<]\s*at\s*[)\]}>]\s*"
       r"|\s+at\s+(?=[\w-]+(?:\s*[(\[{<]\s*dot\s*[)\]}>]\s*|\s+dot\s+))"
       rf"|[ \t]+at[ \t]+(?=[\w-]+(?:\.[\w-]+)*{_TLD}))")
_DOT = r"(?:\s*[(\[{<]\s*dot\s*[)\]}>]\s*|\s+dot\s+|\.)"
OBFUSCATED_EMAIL = re.compile(rf"(?<![\w.+-])(?P<local>[\w.+-]+){_AT}(?P<domain>[\w-]+(?:{_DOT}[\w-]+)+)(?![\w-])",
                              re.IGNORECASE)
LINK = re.compile(r"(?i)\b(?:https?://|www\.|mailto:)[^\s<>\"']+"
                  rf"|(?<![\w@.-])[\w-]+(?:\.[\w-]+)*\.[a-z]{{2,}}/[^\s<>\"']*")
PERCENT = re.compile(r"(?:%[0-9A-Fa-f]{2})+")
_PSEP = r"[ \t.\-‐‑‒–—―]"
PHONE = re.compile(rf"(?<![\w+])(?:\+\d{{1,3}}{_PSEP}*)?(?:\(\d{{1,5}}\){_PSEP}*)?\d{{1,5}}"
                   rf"(?:(?:{_PSEP}{{1,3}}|/)\(?\d{{1,5}}\)?){{0,5}}(?![\w-])"
                   r"|(?<![\w+])\+?\d{7,15}(?![\w-])")
# A date written as a date, and a time: kept by the number rule.
DATE = re.compile(r"(?<![\d./-])(?:(?:19|20)\d\d-(?:0?[1-9]|1[0-2])-(?:0?[1-9]|[12]\d|3[01])"
                  r"|(?:0?[1-9]|[12]\d|3[01])([./-])(?:0?[1-9]|1[0-2])\1(?:(?:19|20)\d\d|\d\d)"
                  r"|(?:0?[1-9]|1[0-2])([./-])(?:0?[1-9]|[12]\d|3[01])\2(?:(?:19|20)\d\d|\d\d))(?![\d])(?![./-]\d)")
TIME = re.compile(r"(?<![\d:])(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?(?![\d:])")
# Digit groups with any separators between them (the number rule counts their digits).
DIGIT_GROUPS = re.compile(r"(?:\+|\((?=\d))?\d+\)?(?:[ \t .\-‐‑‒–—―/()]{1,3}\d+\)?)*")
DIGIT_RUN = re.compile(r"\d{4,}")
# What may stand between two parts of one written name: spaces, a hyphen or an apostrophe
# ("Ann-Smith"), or a particle of one or two letters before an apostrophe ("Ann O'Smith").
_RUN_JOIN = re.compile(r"[ \t]{1,3}|[ \t]?[-‐‑'’][ \t]?|[ \t]{1,3}[^\W\d_]{1,2}['’]")
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_STREET_LONG = (r"street|road|lane|way|avenue|row|close|court|drive|place|crescent|terrace|boulevard|square|hill|"
                r"gardens|grove|mews|parade|walk|rise|green|park|wharf|quay|alley|highway|strasse|straße|gasse|weg|"
                r"platz|allee|rue|calle|via|strada|piazza|plaza|chemin|rua|avenida|carrer")
_STREET_SHORT = r"St|Rd|Ln|Ave|Ct|Dr|Pl|Sq|Blvd|Hwy|Str"
STREET_WORDS = f"{_STREET_LONG}|{_STREET_SHORT}"
_STREET_WORD = f"(?:(?i:{_STREET_LONG})|(?-i:{_STREET_SHORT}|{_STREET_SHORT.upper()}))"
_STREET_FIRST = r"(?i:rue|rua|calle|carrer|via|viale|avenida|chemin|allée|allee|piazza|strada|plaza)"
_COMPOUND = r"[^\W\d_]{2,}(?i:straße|strasse|str\.|gasse|weg|platz|allee|ring|damm|ufer)"
_WORDS = r"(?:[^\W\d_][\w'’-]*[ \t]+)"
# Before a street word with its number after: one or two words, none of them a joining word.
_NAMING = (r"(?<![\w'’-])(?:(?!(?i:the|a|an|and|or|to|of|on|in|at|by|with|from|for|near|via|is|are)\b)"
           r"[^\W\d_][\w'’-]*[ \t]+){1,2}")
_TOWN = r"(?:,[ \t]*(?-i:[A-Z])[\w'-]*(?:[ \t]+(?-i:[A-Z])[\w'-]*){0,2})"
_POSTCODE = (r"(?i:[A-Z]{1,2}\d[A-Z\d]?[ \t]?\d[A-Z]{2}"     # a UK postcode
             r"|[A-Z]\d[A-Z][ \t]?\d[A-Z]\d"                  # a Canadian one
             r"|\d{5}-\d{4})")                                # a US ZIP+4
_HOUSE = r"(?<![\w-])\d{1,5}(?i:[a-z])?"
ADDRESS = re.compile(
    rf"{_HOUSE},?[ \t]+(?P<street>{_WORDS}{{1,3}}{_STREET_WORD})\b\.?(?P<town>{_TOWN})?(?:,?[ \t]+{_POSTCODE})?"  # 12 Orchard Lane
    rf"|{_HOUSE},?[ \t]+{_STREET_FIRST}[ \t]+{_WORDS}{{0,3}}[^\W\d_][\w'’-]*{_TOWN}?"                            # 12 Rue des Lilas
    rf"|(?:{_NAMING}{_STREET_WORD}\.?|{_STREET_FIRST}[ \t]+{_WORDS}{{0,3}}[^\W\d_][\w'’-]*|{_COMPOUND})"
    rf"[ \t]*,?[ \t]*\d{{1,5}}(?i:[a-z])?(?![\w-]){_TOWN}?")                                                      # Orchard Lane 12
FLAT = re.compile(r"\b(?i:flat|apartment|apt|unit|suite|lot)\b\.?[ \t]*#?\d{1,4}(?i:[a-z])?\b"
                  r"(?:,?[ \t]+(?:(?i:the)[ \t]+)?(?-i:[A-Z])[\w'-]*(?:[ \t]+(?-i:[A-Z])[\w'-]*){0,3}" + rf"{_TOWN}?)?"
                  r"|\b(?i:p\.?[ \t]?o\.?[ \t]*box)[ \t]*\d{1,6}\b")
POSTCODE = re.compile(rf"(?<![\w-]){_POSTCODE}(?![\w-])")
# A street named without a house number (R1, DR-62): one to three capitalised words of two letters
# or more (none of them a joining word; "o'Hara" counts; a particle such as "de" or "van" may come
# first) before a street-type word or its abbreviation, the type word in any case: "Saltmarsh Lane",
# "Élise's house, Saltmarsh lane". Its words may be parted by spaces, a tab, a line break (a mail body
# wraps) or a hyphen ("Saltmarsh-Lane"), and a possessive or a hyphened word may follow it
# ("Saltmarsh Lane's end", "Saltmarsh Lane-side"). Matched over the folded text, so an accented
# capital counts. Below full it is a place like a numbered address; a public street ("High Street",
# "Hyde Park") is hidden too: code cannot tell a person's street from a public one.
_STREET_STOP = r"(?i:the|a|an|and|or|to|of|on|in|at|by|with|from|for|near|via|is|are|my|our|your|their|his|her)"
# The type words that come after a street's name (not those that come first: "via", "rue", "calle"...,
# which read as everyday words after a capitalised one: "Friday via PayPal").
_STREET_AFTER = (f"(?:(?i:{'|'.join(w for w in _STREET_LONG.split('|') if w not in _STREET_FIRST)})"
                 f"|(?-i:{_STREET_SHORT}|{_STREET_SHORT.upper()}))")
_STREET_SEP = r"(?:[ \t]*\r?\n[ \t]*|[ \t]+|[ \t]*[-‐‑][ \t]*)"
_STREET_NAME = r"(?:(?-i:[a-z])['’])?(?-i:[A-Z])[\w'’]*[^\W\d_]"
_STREET_PARTICLE = r"(?-i:de|van|von|der|den|du|da|di|la|le|del|della|des|dos|das|ter|ten)"
_STREET_END = r"(?=['’]s(?![\w'’])|[-‐‑][^\W\d_]|(?![\w'’-]))"
BARE_STREET = re.compile(
    rf"(?<![\w'’-])(?:{_STREET_PARTICLE}{_STREET_SEP}){{0,2}}"
    rf"(?:(?!{_STREET_STOP}{_STREET_SEP}){_STREET_NAME}{_STREET_SEP}){{1,3}}{_STREET_AFTER}{_STREET_END}\.?{_TOWN}?")
# In lowercase, the type words that are seldom an everyday word in running text, after one or two
# words that are neither a joining word nor one of a few everyday adjectives ("dinner at saltmarsh
# lane", not "the main road", "a country lane"). "way", "close", "place", "court", "drive", "walk",
# "row", "green" and the like are everyday words: a street written with them in lowercase is not
# caught (DR-62 records the trade-off).
_LOWER_STOP = (r"(?i:the|a|an|and|or|to|of|on|in|at|by|with|from|for|near|via|is|are|was|be|my|our|your|their|"
               r"his|her|its|this|that|these|those|next|same|other|another|any|each|every|no|one|down|up|along|"
               r"across|over|off|into|onto|past|toward|towards|main|high|back|side|busy|quiet|country|dirt|long|"
               r"short|narrow|wide|private|public|little|big|small|major|minor|old|new|wrong|right|open|toll|"
               r"ring|slip|first|last|second|third|dead|end)")
_LOWER_TYPE = r"(?i:lane|road|street|avenue|crescent|terrace|gardens|boulevard|ln|rd|st|ave|blvd)"
_LOWER_SEP = r"(?:[ \t]*\r?\n[ \t]*|[ \t]+)"
BARE_STREET_LOWER = re.compile(
    rf"(?<![\w'’-])(?:(?!{_LOWER_STOP}{_LOWER_SEP})(?-i:[a-z])[\w'’]*[^\W\d_]{_LOWER_SEP}){{1,2}}"
    rf"{_LOWER_TYPE}{_STREET_END}\.?{_TOWN}?")


def join_wrapped_streets(text: str) -> str:
    """A street the text's line breaks part ("Saltmarsh\nLane": a wrapped mail body) on one line, for
    a path that reads line by line (gateway.ask): the scrubber then finds it as it does on one line."""
    def joined(m, t: str) -> str:
        found = m.group()
        return re.sub(r"[ \t]*\r?\n[ \t]*", " ", found) if "\n" in found else found
    for pattern in (BARE_STREET, BARE_STREET_LOWER):
        text = _sub(pattern, text, joined)
    return text


def place_key(value: str) -> str:
    """A place's key for its placeholder: folded, lowercase, its words parted by single spaces (a
    comma, a hyphen or a line break as a space), so one street written two ways is one place."""
    return " ".join(re.sub(r"[,\-‐‑]", " ", fold(value).lower()).split())


_HOUSE_NUMBER = re.compile(r"(?<![\w-])\d{1,5}(?i:[a-z])?(?![\w-])")


def street_key(value: str) -> str:
    """A street's key for its place placeholder: `place_key` without the house number, the town or
    the postcode after it, so "14 Rosemary Lane", "Rosemary Lane 14, Pellmore" and "Rosemary Lane"
    in one result are one place with one placeholder (round 2, privacy LOW 2)."""
    street = re.sub(rf"(?:,?[ \t]+{_POSTCODE})$", "", fold(value).strip())
    street = re.sub(rf"{_TOWN}$", "", street)
    return place_key(_HOUSE_NUMBER.sub(" ", street)) or place_key(value)


def _caseless(word: str) -> bool:
    """Whether a word is written in a script without capitals (a letter that is neither upper nor
    lower case: CJK, Thai, Arabic, Hebrew, Devanagari...)."""
    return bool(word) and unicodedata.category(word[0]) == "Lo"


def _closing(value: str) -> str:
    """A ")" the match took that closes a bracket opened before it ("(..., +1 415 555 0134)"): it
    stays in the text, after the placeholder."""
    return ")" if value.endswith(")") and value.count(")") > value.count("(") else ""


def _keep_or_number(m: _Found, text: str) -> str:
    """Digit groups of seven digits or more in all are a number, unless every run is a year."""
    value = m.group()
    runs = re.findall(r"\d+", m.folded())
    if sum(len(r) for r in runs) >= 7 and not all(len(r) == 4 and 1900 <= int(r) <= 2100 for r in runs):
        return NUMBER + _closing(value)
    return value


def _run(m: _Found, text: str) -> str:
    """A run of four digits or more is a number, unless it is a year standing alone."""
    s, e = m.start(), m.end()
    alone = (s == 0 or not text[s - 1].isalpha()) and (e == len(text) or not text[e].isalpha())
    return m.group() if alone and len(m.folded()) == 4 and 1900 <= int(m.folded()) <= 2100 else NUMBER


# --- words that are no one's name -------------------------------------------------------------------

# (Kept here, beside the scrubber, so the worded path (gateway.ask) and the placement of an outsider's
# words (`Scrubber.outsider`, DR-75) read one list.)
# Words of a question kept as written in the answer at summary, capitalised or not: the words a
# question is asked with, the days and months, the domains. (A name among them is the residual
# DR-39 states: it crosses as the caller wrote it, the same whether the store holds it or not.)
KEEP = frozenset(
    "who whom whose what when where which why how did does do is are was were has have had can could will would "
    "should any anyone tell show list give please the this that these those my me i and or but for from with "
    "today tomorrow yesterday week month year monday tuesday wednesday thursday friday saturday sunday january "
    "february march april may june july august september october november december mail email calendar errand "
    "errands".split())
# Words often written with a capital that are no one's name (with KEEP's): below full, a capitalised
# word of an answer is taken out as a name (`names_out`) unless it is one of these, at a sentence's
# start, or a word of what the reads gave the model (DR-39). They never join a name taken out next
# to them either.
COMMON = KEEP | frozenset(
    "a an of in on at to by as into onto about above after before between during under over up down out off "
    "per via than then there here it its they them their we us our you your yours he she him her his hers "
    "not no yes none nothing all some most more less many much few several each every both either neither also "
    "only just still yet already again too very so if else while because since until unless although though "
    "however therefore otherwise instead meanwhile note notes summary total totals overview count counts "
    "number numbers ok okay sure sorry unfortunately thanks thank hello hi dear regards best kind warm cheers "
    "next last first second third new old open opened closed done due overdue waiting pending read unread sent "
    "received inbox outbox board list lists area areas life domain domains level levels basics full record records "
    "event events meeting meetings appointment appointments task tasks reminder reminders thread threads message "
    "messages reply replies answer answers question questions ticket tickets card cards approval approvals "
    "person people place places organisation organisations organization organizations contact detail details "
    "name names link links phone address removed someone user page morning afternoon evening night noon midnight "
    "am pm utc gmt mon tue tues wed thu thur thurs fri sat sun jan feb mar apr jun jul aug sep sept oct nov dec "
    "spring summer autumn fall winter weekend weekday weekdays weekly daily monthly yearly hour hours minute "
    "minutes day days weeks months years ask call write send check see reply text meet book pay buy remind let "
    "try look keep follow find get make take bring visit wait".split()) | frozenset(
    # (the third review) A modest lexicon of nouns an answer writes with a capital, and of widely known
    # services and bodies, generic and public: fixed here, never read from the store, so a word of it
    # reads the same whether the store holds it as someone's name or not. No common given name is in it.
    "important urgent action info tip tips step steps option options reason result results example overall "
    "finally upcoming recent recently tonight everything something anything nothing nobody everyone "
    "subject date time location status re fwd fw fyi cc bcc attachment attachments note reminder "
    "work personal family friends health finance finances money travel chores chore admin misc other others "
    "general home house flat apartment garden kitchen garage office school class lesson homework exam course "
    "dentist doctor clinic hospital pharmacy prescription surgery vet gym yoga checkup appointment physio "
    "budget invoice invoices receipt receipts order orders delivery deliveries shipping shipment parcel package "
    "payment payments bills rent mortgage insurance tax taxes bank account accounts statement statements "
    "subscription subscriptions renewal login password security alert alerts warning notice newsletter "
    "sale sales discount offer offers coupon promo deal deals refund return returns update updates "
    "review reviews report reports project projects plan plans agenda team teams standup sync workshop "
    "dinner lunch breakfast brunch coffee birthday anniversary wedding party holiday holidays vacation trip "
    "flight flights hotel train bus taxi car parking service repair plumber electrician cleaner cleaning "
    "groceries grocery shopping laundry water electricity gas energy broadband internet mobile laptop "
    "computer printer router wifi wi fi bluetooth usb pdf url api sms otp pin faq tv id "
    "invitation invite confirmation booking reservation concert movie film library museum church "
    # (DR-96) words a headline of the user's own starts with, now that every record's free text below
    # full is read without the store: generic, never read from the store, so they read the same either way
    "accepted declined tentative cancelled canceled forwarded ring email collect return renew fix clean "
    "drop replace sort quick room photos photo walk books book video choir swim swimming design following "
    "borrowing timesheet rehearsal quiz cafe session extra market pool draft audit schedule catch chat talk "
    "picnic game games match practice training club group run running cycling ride drinks drink tea cake fair "
    "festival show gig recital move moving packing pickup street mum mom dad gran grandma grandpa granny "
    "christmas easter halloween thanksgiving hanukkah diwali ramadan eid "
    "mr mrs ms mx dr prof uk us usa eu un "
    "amazon prime google gmail youtube microsoft outlook hotmail apple icloud iphone ipad mac macbook android "
    "samsung facebook instagram whatsapp messenger twitter linkedin github gitlab slack zoom skype dropbox "
    "netflix spotify paypal stripe ebay etsy uber lyft airbnb expedia tripadvisor ikea tesco walmart costco "
    "visa mastercard amex dhl ups fedex usps nhs irs hmrc dvla dmv gp vat bbc cnn wikipedia reddit tiktok "
    "pinterest yahoo bing chrome firefox safari linux openai chatgpt anthropic adobe oracle intel nvidia "
    "nike lidl aldi asda ocado deliveroo revolut monzo venmo zelle shopify trello notion jira atlassian "
    "figma canva duolingo strava fitbit garmin kindle audible hulu steam xbox playstation nintendo vodafone "
    "verizon comcast xfinity post".split())


# --- the people directory --------------------------------------------------------------------------------

ROLE_WORDS = frozenset({
    "accounts", "admin", "alerts", "appointments", "bills", "billing", "bookings", "contact", "customercare",
    "donotreply", "do-not-reply", "enquiries", "events", "hello", "help", "info", "invoices", "mail",
    "mailer-daemon", "marketing", "news", "newsletter", "no-reply", "noreply", "notices", "notifications",
    "office", "offers", "orders", "postmaster", "receipts", "reception", "reservations", "sales", "service",
    "shop", "statements", "support", "team", "tickets", "updates"})
# Words that join or title a name rather than being one.
_NOT_NAMES = frozenset("""
    at of the and for from via by on in to with van von der den de la le du da di del dos das y mr mrs ms mx
    dr jr sr""".split())
# Company words an organisation's display name may carry that are no one's name: what kind of
# business it is. Any other word of an organisation's display name counts as a name.
_COMPANY_WORDS = ROLE_WORDS | frozenset("""
    ltd limited inc llc gmbh plc co corp company group services customer care desk online bank energy power
    electric gas water utilities council school college university library clinic surgery dental dentist
    pharmacy health medical hospital vet store stores market supermarket grocers foods hardware books travel
    transit rail railway bus airline airlines taxi post parcel delivery express mobile telecom broadband
    internet insurance finance credit mortgage homes property estates agents garage motors gym club hotel
    restaurant cafe cinema theatre museum""".split())
NAME_PART = re.compile(r"^[A-Za-z][A-Za-z'-]+$")
_NAME_WORD = re.compile(r"[^\W\d_]+(?:['’`´][^\W\d_]+)*")
_APOSTROPHE = r"[\s'’`´]?"
_BEFORE, _AFTER = r"(?<![^\W\d_])", r"(?![^\W\d_])"     # not inside a word of letters
_SPACED = re.compile(r"(?<![^\W_])(?:[^\W\d_][ \t.·_-]){3,}[^\W\d_](?![^\W_])")
_PAIR = re.compile(r"(?<![^\W_])(?=(?P<pair>[^\W\d_]{2,}[\s.'’_-]{1,2}[^\W\d_]{2,})(?![^\W_]))")
_MIXED = re.compile(r"(?<![^\W_])(?=[^\W_]*\d)(?=[^\W_]*[^\W\d_])[^\W_]{4,}(?![^\W_])")
_LEET = str.maketrans("0134578@$", "oieastbas")
# A word of an outsider's text (`Scrubber.outsider`): letters, an apostrophe inside ("O'Brennagh").
_OUTSIDER_WORD = re.compile(r"[^\W\d_]+(?:['’`´][^\W\d_]+)*")


def _name_from_local(address: str) -> str | None:
    """`briony.ashdown@...` -> "Briony Ashdown"; a local part that is not two or more name-like
    parts gives nothing."""
    local = address.split("@", 1)[0]
    parts = [p for p in re.split(r"[._-]+", local) if p]
    if len(parts) < 2 or not all(NAME_PART.match(p) and len(p) > 1 for p in parts):
        return None
    return " ".join(p[:1].upper() + p[1:] for p in parts)


def _plain_name(name: str | None) -> str | None:
    if not name:
        return None
    name = " ".join(normalise(name).replace('"', " ").split())
    if not name or "@" in name or not any(c.isalpha() for c in name):
        return None
    return name


def is_role(address: str) -> bool:
    local = address.split("@", 1)[0].strip().lower()
    return local in ROLE_WORDS or local.startswith(("noreply", "no-reply"))


def name_parts(name: str) -> list[str]:
    """The parts of a name that may point at a person: words of letters, two or more, in any case
    (`O'Brennagh` one part), without the words that join or title names."""
    return [w for w in _NAME_WORD.findall(normalise(name)) if len(fold_key(w)) > 1 and fold_key(w) not in _NOT_NAMES]


def _part_pattern(part: str) -> str:
    """A part as a pattern: an apostrophe name in any spelling (`O'Brennagh`, `OBrennagh`, `O Brennagh`)."""
    pieces = re.split(r"['’`´]", part)
    return _APOSTROPHE.join(re.escape(fold(p)) for p in pieces)


def _named(named) -> dict[str, str | None]:
    """The named organisations as {domain: label}: a mapping as given, or domains alone (no label)."""
    if isinstance(named, Mapping):
        items = named.items()
    else:
        items = ((d, None) for d in named)
    return {str(d).strip().lower().rstrip("."): (str(label).strip() or None) if label else None for d, label in items}


def _settle(people: dict) -> None:
    """Organisations by their address; a name the user's own addresses carry is the user's, whoever
    else it was read for."""
    selves = {k for k, p in people.items() if p.is_self}
    for key, person in people.items():
        person.is_org = not person.is_self and is_role(key)
        if not person.is_self and any(person.names & people[s].names for s in selves):
            person.names -= set().union(*(people[s].names for s in selves))


def _streets(texts) -> set[str]:
    """The streets some texts name (a number and a street of a capital's word)."""
    streets = set()
    for t in texts:
        if t:
            for m in ADDRESS.finditer(normalise(t)):
                if m.group("street") and m.group("street")[0].isupper():
                    streets.add(" ".join(m.group("street").split()))
    return streets


def _address(value: str | None) -> str:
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


def _sent(m: dict) -> bool:
    """A message the user sent: the importer's `out`, which it gives only to the copy in a folder the
    settings name as sent (DR-86), and never a copy kept in the inbox (an outsider can write the
    user's own address as the sender, or a Message-ID the user sent)."""
    return m["direction"] == "out" and (m.get("folder") or "").upper() != "INBOX"


# The local parts of a list's own addresses (its owner, its requests, its bounces): never a correspondent.
_LIST_LOCAL = re.compile(r"^(?:owner-.+|.+-(?:owner|request|bounces?|admin))$")


def correspondent_address(address: str) -> bool:
    """Whether an address the user wrote to can be a correspondent (DR-88): not a role (`noreply@`,
    `info@`, `support@`, `notifications@`, `mailer-daemon@`...) nor a list's own address."""
    local = address.split("@", 1)[0]
    return "@" in address and not is_role(address) and not _LIST_LOCAL.match(local)


def _own_mail(m: dict, correspondents) -> bool:
    if m["direction"] == "out":
        return _sent(m)
    # A list's or a bulk sender's message is an outsider's, whatever its From (DR-88): those headers
    # can only make it less trusted.
    return not m.get("list_mail") and _address(m["from_address"]) in correspondents


def _made_by(e: dict, selves, own: Own) -> bool:
    """An event the user made (DR-87): one of a calendar the settings mark as the user's own events,
    with no organiser or one of the user's own addresses. ORGANIZER is the sender's to write: it
    can only make an event an invite, never the user's."""
    if not (own.every_calendar or e.get("calendar") in own.calendars):
        return False
    organizer = e.get("organizer")
    if not organizer:
        return True
    name, address = parseaddr(organizer)
    return _address(address or organizer) in selves


@dataclass
class Person:
    key: str                                  # the gateway's handle: the person's address
    names: set[str] = field(default_factory=set)
    is_self: bool = False
    is_org: bool = False

    @property
    def shown_name(self) -> str:
        """The name a full-level record shows: the longest the store gives, else the address."""
        return max(sorted(self.names), key=len) if self.names else self.key


class Directory:
    """The people the store holds, by address, and the name tokens that point at each; the
    streets the store's words name; the organisations the user named as safe to name, with the
    label each is shown by. Its people are those the store's own side of the records gives (DR-75):
    the user's sent mail, the people the user wrote to or invited, the mail those people sent, the
    events the user made. A name only an outsider's record gives (a sender the user never wrote
    to, an invite the user did not make: `shadow`) is no one's: wherever it stands it is
    `[a name]`, and it never makes a known person's name shared."""

    def __init__(self, people: dict[str, Person], *, streets: set[str] | frozenset = frozenset(),
                 named_organisations=frozenset(), shadow=frozenset(), correspondents=frozenset(), own: Own = Own()):
        self.people = people
        self.own = own
        self.named = _named(named_organisations)
        self.named_organisations = frozenset(self.named)
        self.selves = frozenset(k for k, p in people.items() if p.is_self)
        # the addresses whose mail is read against the store: those the user wrote to or invited
        self.correspondents = frozenset(a.strip().lower() for a in correspondents) - self.selves
        # The words of the user's labels (and named domains) are no one's name when an
        # organisation's display name carries them; a person's name always counts.
        exempt = set(_COMPANY_WORDS)
        for domain, label in self.named.items():
            exempt |= {fold_key(w) for w in name_parts(label or "")}
            exempt |= {fold_key(w) for w in re.split(r"[.-]+", domain) if w}
        # the words of the user's labels and named domains: no one's name in an outsider's words either
        self.label_words = frozenset({fold_key(w) for label in self.named.values() for w in name_parts(label or "")}
                                     | {fold_key(w) for d in self.named for w in re.split(r"[.-]+", d) if w})
        self.tokens: dict[str, set[str]] = {}           # fold_key(name or part) -> person keys
        self.shadow: set[str] = set()                   # fold_key(name or part) of an outsider's name
        self.locals: dict[str, str] = {}                # an address's local part -> its person
        long_names, short_names = set(), set()

        def keys_of(parts: list[str]) -> list[str]:
            keys = []
            if len(parts) > 1:
                keys.append(fold_key("".join(parts)))
                long_names.add(r"[\s._'’-]*".join(_part_pattern(p) for p in parts))
            for part in parts:
                keys.append(fold_key(part))
                (long_names if len(fold_key(part)) > 2 else short_names).add(_part_pattern(part))
                pieces = [p for p in re.split(r"['’`´]", part) if len(fold_key(p)) > 2]
                if len(pieces) > 1 or (pieces and pieces[0] != part):
                    for piece in pieces:
                        keys.append(fold_key(piece))
                        long_names.add(re.escape(fold(piece)))
            return keys

        for person in people.values():
            if not person.is_org:
                local = person.key.split("@", 1)[0]
                if len(local) >= 4:
                    self.locals[local] = person.key
            for name in person.names:
                parts = name_parts(name)
                if person.is_org:
                    parts = [p for p in parts if fold_key(p) not in exempt]
                for key in keys_of(parts):
                    self.tokens.setdefault(key, set()).add(person.key)
        # An outsider's name is no one's (DR-75), and it is no reason to hide the user's own ordinary
        # words: its company words, the labels' words and the common words are never one of its parts,
        # and it is taken only where the text writes it with a capital (`_runs`).
        for name in shadow:
            parts = [p for p in name_parts(name) if fold_key(p) not in exempt and fold_key(p) not in COMMON]
            self.shadow.update(key for key in keys_of(parts) if key not in self.tokens)
        # Whole names first; parts of three letters or more in any case, shorter ones as written. A
        # plural "s" and trailing digits are taken in ("the Ashdowns", "briony2"); a possessive
        # "'s" stays after it.
        alternatives = []
        if long_names:
            alternatives.append("(?i:" + "|".join(sorted(long_names, key=len, reverse=True)) + ")")
        if short_names:
            alternatives.append("|".join(sorted(short_names, key=len, reverse=True)))
        self.pattern = (re.compile(rf"{_BEFORE}(?P<name>{'|'.join(alternatives)})[sS]?\d*{_AFTER}")
                        if alternatives else None)
        self.streets = frozenset(" ".join(s.split()) for s in streets if len(s.split()) >= 2)
        # The streets the store's words name, as the store wrote them (capitals as written, accents
        # folded; words parted as the bare rule allows). It runs after the bare rule, which takes every
        # form of a capitalised street first; a street this one alone took would differ with what the
        # store holds (DR-39), so it takes none in lowercase either (DR-62).
        self.street_pattern = (re.compile(
            rf"{_BEFORE}(?:{'|'.join(_STREET_SEP.join(re.escape(w) for w in fold(s).split()) for s in sorted(self.streets, key=len, reverse=True))})"
            rf"{_AFTER}{_TOWN}?") if self.streets else None)

    @classmethod
    def from_rows(cls, *, mail: list[dict], headers: list[dict], events: list[dict], texts: list[str] = (),
                  named_organisations=frozenset(), own: Own = Own()) -> "Directory":
        """The directory from the store's rows (DR-75): the people and names of the records the user's
        side wrote (`own_mail`, `own_event`), the names of the others as no one's (`shadow`), and the
        streets that the user's side's words and `texts` (the errands') name. Who the user is comes
        from the settings' addresses (`own`) and the senders of the sent folder's own copies alone,
        never from a header of a copy kept anywhere else (DR-86)."""
        people: dict[str, Person] = {}
        shadow: set[str] = set()
        sent = [m for m in mail if _sent(m)]
        selves = ({_address(m["from_address"]) for m in sent} | {_address(a) for a in own.addresses}) - {""}
        sent_folders = {(m.get("account"), m.get("folder")) for m in sent}
        made = [e for e in events if _made_by(e, selves, own)]
        correspondents = {_address(a) for m in sent for a in (m["to_addresses"] or []) + (m["cc_addresses"] or [])}
        correspondents |= {_address(a) for e in made for a in e.get("attendees") or []}
        correspondents = {a for a in correspondents - selves if correspondent_address(a)}

        def add(address: str | None, name: str | None = None, *, is_self: bool = False) -> None:
            if not address or "@" not in address:
                return
            key = address.strip().lower()
            person = people.setdefault(key, Person(key))
            person.is_self = person.is_self or is_self
            for each in (_plain_name(name), _name_from_local(key)):
                if each and each.lower() != key:
                    person.names.add(each)

        def outsider(address: str | None, name: str | None = None) -> None:
            for each in (_plain_name(name), _name_from_local((address or "").strip().lower())):
                if each:
                    shadow.add(each)

        own_texts = list(texts)
        for address in sorted(selves):
            add(address, is_self=True)
        for m in mail:
            if _own_mail(m, correspondents):
                add(m["from_address"], m["from_name"], is_self=_sent(m))
                for a in (m["to_addresses"] or []) + (m["cc_addresses"] or []):
                    add(a)
                own_texts.append(m.get("subject"))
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
            mine = _made_by(e, selves, own)
            for a in [e.get("organizer"), *(e.get("attendees") or [])]:
                name, address = parseaddr(a or "")
                (add if mine else outsider)(address or a, name)
            if mine:
                own_texts += [e.get(f) for f in ("summary", "location", "description")]
        _settle(people)
        return cls(people, streets=_streets(own_texts), named_organisations=named_organisations, shadow=shadow,
                   correspondents=correspondents, own=own)

    @classmethod
    def load(cls, conn, named_organisations=frozenset(), texts: list[str] = (), own: Own = Own()) -> "Directory":
        """The directory from the store's mail and calendar, with other words that may name
        streets (`texts`: the errands' words, which gateway.records reads), and what the settings
        say is the user's own (`own`)."""
        def rows(sql: str) -> list[dict]:
            cur = conn.execute(sql)
            names = [d.name for d in cur.description]
            return [dict(zip(names, r)) for r in cur.fetchall()]
        mail = rows("select account, direction, folder, from_address, from_name, to_addresses, cc_addresses, "
                    "subject, list_mail from silver.mail")
        events = rows("select calendar, organizer, attendees, summary, location, description "
                      "from bronze.calendar_events")
        return cls.from_rows(
            mail=mail, headers=rows("select account, folder, header_from, header_to, header_cc, list_mail "
                                    "from bronze.mail_messages"),
            events=events, texts=list(texts), named_organisations=named_organisations, own=own)

    def own_mail(self, r: dict) -> bool:
        """Whether a message's words are the user's side's (DR-75): one the user sent (the sent
        folder's own copy, never one kept elsewhere, whatever its From or Message-ID says, DR-86),
        or one from an address the user wrote to or invited that no list or bulk sender sent (DR-88).
        Below full, any other message's subject is an outsider's (`Scrubber.outsider`)."""
        return _own_mail(r, self.correspondents)

    def own_event(self, r: dict) -> bool:
        """Whether an event's words are the user's (DR-87): one of a calendar the settings mark as the
        user's own events, with no organiser or organised from the user's own address. Below full,
        any other event's summary and place are an outsider's, and its people are counted."""
        return _made_by(r, self.selves, self.own)

    @classmethod
    def of_shown(cls, shown, texts: list[str] = (), named_organisations=frozenset()) -> "Directory":
        """The directory of exactly the people some reads at full showed in clear, from those reads'
        own record of them (`shown`: (address, name shown, is the user) as `layouts.Lines` noted
        each), and the streets those reads' own words name. Nothing here asks the store: whether it
        holds anyone else, or anything else of these people, is never read (DR-39)."""
        people: dict[str, Person] = {}
        for address, name, is_self in shown:
            key = (address or "").strip().lower()
            if "@" not in key:
                continue
            person = people.setdefault(key, Person(key))
            person.is_self = person.is_self or bool(is_self)
            for each in (_plain_name(name), _name_from_local(key)):
                if each and each.lower() != key:
                    person.names.add(each)
        _settle(people)
        return cls(people, streets=_streets(texts), named_organisations=named_organisations)

    def get(self, address: str | None) -> Person | None:
        return self.people.get((address or "").strip().lower()) if address else None

    def person_for(self, address: str) -> Person:
        """The directory's person for an address, or one made for it now (an organisation by its
        local part)."""
        key = address.strip().lower()
        return self.people.get(key) or Person(key, is_org=is_role(key))

    def who_is(self, name: str) -> str | None:
        """The one person (not an organisation) a name or name part points at, else None."""
        keys = self.tokens.get(fold_key(name), set())
        persons = [k for k in keys if not self.people[k].is_org]
        return persons[0] if len(persons) == 1 else None

    def names_a_person(self, text: str) -> bool:
        """Whether a text (a domain, a label) holds a known name or name part of three letters or
        more anywhere in it, even run into other letters (an outsider's name too: a label is hidden
        then, never shown for it)."""
        folded = fold_key(text)
        return any(len(token) > 2 and token in folded for token in (*self.tokens, *self.shadow))

    def label(self, domain: str) -> str | None:
        """What a named organisation is shown by: the user's label for it (else its domain), unless
        the domain or the label names someone; an organisation not named: None."""
        if domain not in self.named:
            return None
        label = self.named[domain] or domain
        return None if self.names_a_person(domain) or self.names_a_person(label) else label


class Scrubber:
    """Lays a record's text out below `full` for one session: see the module's words."""

    def __init__(self, directory: Directory, session: Session):
        self.directory, self.session = directory, session
        self.contacts = 0          # contact details replaced by a placeholder in this result
        self.removed = 0           # credentials removed
        # each contact detail held back: its record, placeholder and value, and what labels it in
        # whichever session collects it (`layouts.release`): its label and its owner's (kind, key)
        self.held: list[dict] = []
        # the placeholders this result's structured fields gave (`who`): the only ones a worded
        # answer drawing on it may keep (`ask.placeholders_of`, DR-102); never one of free text
        self.given: list[str] = []
        self.record: int | None = None
        self._numbers: dict[tuple[str, str | None], list[str]] = {}

    def _hold(self, placeholder: str, value: str, label: str, owner: str | None) -> str:
        self.contacts += 1
        ref = self.session.lookup(owner) if owner else None
        self.held.append({"record": self.record, "placeholder": placeholder, "value": value, "label": label,
                          "of": list(ref) if ref else owner})
        return placeholder

    def _contact(self, what: str, owner: str | None, value: str, same: str | None = None) -> str:
        """`[phone of Person A]`; a second phone of theirs in this answer `[phone 2 of Person A]`
        (`same`: what makes two spellings one detail, such as the address an email is). A detail no
        one in particular owns (no owner, or `someone`: every one in free text below full) is the
        fixed word of its kind (`[a phone]`), with no number and no owner, each occurrence held on its
        own: the text never says whether two details, in one record or in two, are one (DR-100)."""
        if owner is None or owner == SOMEONE:
            word = CONTACT_WORDS[what]
            return self._hold(word, value, word[1:-1], None)
        seen = self._numbers.setdefault((what, owner), [])
        key = same or fold_key(value) or value
        if key not in seen:
            seen.append(key)
        n = seen.index(key) + 1
        label = what if n == 1 else f"{what} {n}"
        return self._hold(f"[{label} of {owner}]" if owner else f"[{label}]", value, label, owner)

    def who(self, address: str | None, fallback_name: str | None = None) -> str:
        """A person as a caller below full sees them: a placeholder, "the user", or an
        organisation: its placeholder, or, where the user named its domain as safe to name, the
        label they gave it (scrubbed), never the sender's own display name."""
        if not address:
            return SOMEONE
        person = self.directory.person_for(address)
        if person.is_self:
            return USER
        if person.is_org:
            domain = person.key.split("@", 1)[1]
            label = self.directory.label(domain)
            shown = self.text(label) if label else ""
            return shown or self._given(self.session.placeholder("organisation", domain))
        return self._given(self.session.placeholder("person", person.key))

    def _given(self, placeholder: str) -> str:
        """A placeholder a structured field gave: the worded answer may say it back (DR-102)."""
        if placeholder not in self.given:
            self.given.append(placeholder)
        return placeholder

    def owner(self, address: str | None) -> str | None:
        """The placeholder of the person whose record this is, if a person's."""
        person = self.directory.get(address)
        if person is None or person.is_self or person.is_org:
            return None
        return self.session.placeholder("person", person.key)

    def _email_owner(self, address: str) -> str:
        """An address's own owner: its person, the user, its organisation, else someone."""
        person = self.directory.get(address)
        if person is None:
            return SOMEONE
        return self.who(person.key)

    def text(self, value: str | None, owner: str | None = None, marks: bool = False) -> str:
        """The store-aware path: credentials removed, contact details and places as placeholders
        (phones and addresses owned by `owner`'s person, when there is one; a detail no one known
        owns is the fixed word of its kind, `[an email]`, `[a phone]`, DR-100), other numbers
        `[number]`, names the directory knows as placeholders. Never a record's free text below full
        (DR-96: that is `words`); the worded path's answer, whose directory holds only the people its
        reads at full showed (`Directory.of_shown`), and a named organisation's label."""
        if not value:
            return ""
        # The marks this method sets dates aside with (plane 15, private use), any other private-use
        # character, noncharacter or unassigned code point are taken out of the record first, and
        # again after percent-decoding (any form that decodes to one): a record holding one must
        # neither break the layout, nor stand for a date, nor split a name or a number (R1). `marks`:
        # the worded path's own marks (gateway.ask, which cleaned the answer before setting them)
        # stay; one that percent-decoding would make never does.
        text, n = without_credentials(without_private(normalise(value), keep_marks=marks))
        self.removed += n
        # A byte that is no UTF-8 decodes to U+FFFD: taken out as a private mark is ("Otti%ED%A0%80lie").
        text = PERCENT.sub(lambda m: without_private(unquote(m.group())).replace(chr(0xFFFD), ""), text)
        whose = (lambda: self.owner(owner)) if owner else (lambda: None)

        # Dates and times stand aside while numbers are read.
        kept: list[str] = []

        def aside(m: _Found, text: str) -> str:
            kept.append(m.group())
            return chr(0xF0000 + len(kept) - 1)

        def link(m: _Found, text: str) -> str:
            # A link that carries an address, or a known address's local part, is that address.
            url = m.group()
            plain = unquote(url).casefold()
            found = EMAIL.search(fold(plain))
            if found:
                address = re.sub(r"\s", "", found.group(0))
                return self._contact("email", self._email_owner(address), url, address)
            for local, person in self.directory.locals.items():
                if re.search(rf"(?<![a-z0-9]){re.escape(local)}(?![a-z0-9])", plain):
                    return self._contact("email", self.who(person), url, person)
            return LINK_SHOWN

        def obfuscated(m: _Found, text: str) -> str:
            address = (m.folded("local") + "@" + re.sub(_DOT, ".", m.folded("domain"), flags=re.I)).lower()
            return self._contact("email", self._email_owner(address), m.group(), address)

        def email(m: _Found, text: str) -> str:
            address = re.sub(r"\s", "", m.folded()).lower()
            return self._contact("email", self._email_owner(address), m.group(), address)

        def phone(m: _Found, text: str) -> str:
            value = m.group()
            if ISO_DATE.match(value) or not 7 <= _digits(m.folded()) <= 15:
                return value
            tail = _closing(value)
            return self._contact("phone", whose(), value[:len(value) - len(tail)]) + tail

        def address(m: _Found, text: str) -> str:
            # In a person's own record, a street address is their contact detail; anywhere else, a
            # personal place (an organisation's address is hidden too: code cannot tell them apart).
            value, mine = m.group(), whose()
            if mine is not None:
                return self._contact("address", mine, value)
            return self.session.placeholder("place", place_key(m.folded()))

        def street(m: _Found, text: str) -> str:
            # A street, with its house number or without: one place, one placeholder (round 2)
            value, mine = m.group(), whose()
            if mine is not None:
                return self._contact("address", mine, value)
            return self.session.placeholder("place", street_key(m.folded()))

        text = _sub(DATE, text, aside)
        text = _sub(TIME, text, aside)
        text = _sub(LINK, text, link)
        text = _sub(OBFUSCATED_EMAIL, text, obfuscated)
        text = _sub(EMAIL, text, email)
        text = _sub(FLAT, text, address)
        text = _sub(ADDRESS, text, street)
        # A street named without a number before the store's known streets: its placeholder's letter
        # never depends on whether the store names it (DR-39).
        text = _sub(BARE_STREET, text, street)
        text = _sub(BARE_STREET_LOWER, text, street)
        if self.directory.street_pattern is not None:
            text = _sub(self.directory.street_pattern, text, street)
        text = _sub(POSTCODE, text, address)
        text = _sub(PHONE, text, phone)
        text = _sub(DIGIT_GROUPS, text, _keep_or_number)
        text = _sub(DIGIT_RUN, text, _run)
        text = re.sub("[\U000F0000-\U000FFFFD]", lambda m: kept[ord(m.group()) - 0xF0000], text)
        return self._names(text)

    def words(self, value: str | None) -> str:
        """A record's free text below full (DR-96, "item 6"): a subject, an event's summary or place,
        an errand's title, whoever wrote it. One rule: free text is never read against the store, so
        it always takes the outsider's path (`outsider`, DR-75). The store's people reach a page
        below full only through its structured fields (`who`)."""
        return self.outsider(value)

    def outsider(self, value: str | None) -> str:
        """Below full, a record's free text (DR-75 for an outsider's words; since DR-96 every record's
        free text, the user's side's too: `words`), placed
        without asking the store, so they read the same whether it holds anyone they name or not:
        credentials removed, other numbers as in `text`; every email address (a link carrying one,
        written out or encoded), phone number and postal address the fixed word of its kind, with no
        number and no owner (`[an email]`, `[a phone]`, `[an address]`, DR-100), each held on its own;
        text shaped like a placeholder or a mark (`Person B`, `[email of Person B]`, `the user`)
        `[a person]` (DR-102); and every word written with a capital that is not a COMMON word nor a
        word of a named organisation's label `[a person]` (words next to each other one). Never a
        person's or a place's placeholder, and never "the user"."""
        if not value:
            return ""
        text, n = without_credentials(without_private(normalise(value)))
        self.removed += n
        text = PERCENT.sub(lambda m: without_private(unquote(m.group())).replace(chr(0xFFFD), ""), text)
        kept: list[str] = []
        marks: list[str] = []          # the set-aside characters of the contact details held

        def aside(m: _Found, text: str) -> str:
            kept.append(m.group())
            return chr(0xF0000 + len(kept) - 1)

        def contact(what: str, value: str, same: str | None = None) -> str:
            # the mark set aside like a date, so no later pass reads it
            kept.append(self._contact(what, None, value, same))
            marks.append(chr(0xF0000 + len(kept) - 1))
            return marks[-1]

        def link(m: _Found, text: str) -> str:
            found = EMAIL.search(fold(unquote(m.group()).casefold()))
            return contact("email", m.group(), re.sub(r"\s", "", found.group(0))) if found else LINK_SHOWN

        def email(m: _Found, text: str) -> str:
            return contact("email", m.group(), re.sub(r"\s", "", m.folded()).lower())

        def obfuscated(m: _Found, text: str) -> str:
            return contact("email", m.group(),
                           (m.folded("local") + "@" + re.sub(_DOT, ".", m.folded("domain"), flags=re.I)).lower())

        def phone(m: _Found, text: str) -> str:
            value = m.group()
            if ISO_DATE.match(value) or not 7 <= _digits(m.folded()) <= 15:
                return value
            tail = _closing(value)
            return contact("phone", value[:len(value) - len(tail)]) + tail

        def address(m: _Found, text: str) -> str:
            return contact("address", m.group(), place_key(m.folded()))

        text = _sub(DATE, text, aside)
        text = _sub(TIME, text, aside)
        text = _sub(LINK, text, link)
        text = _sub(OBFUSCATED_EMAIL, text, obfuscated)
        text = _sub(EMAIL, text, email)
        for pattern in (FLAT, ADDRESS, BARE_STREET, BARE_STREET_LOWER, POSTCODE):
            text = _sub(pattern, text, address)
        text = _sub(PHONE, text, phone)
        text = _sub(DIGIT_GROUPS, text, _keep_or_number)
        text = _sub(DIGIT_RUN, text, _run)
        # text shaped like a placeholder or a mark ("Person B", "[email of Person B]", "the user") is
        # no placeholder the gateway gave (DR-102); after the contact details (DR-103), so an address
        # such as jo@PLACE-UK.EXAMPLE is still an email, never split by it
        # A shape that holds a detail set aside ("[email of jo@x.example]", "[an email jo@x.example]")
        # keeps it after its `[a person]`: a held detail always shows its mark, and no mark is ever
        # left inside a bracket shaped like another (round 3d's LOW 4).
        text = _sub(_PLACEHOLDER_SHAPED, text,
                    lambda m, t: A_PERSON + "".join(" " + c for c in _SET_ASIDE.findall(m.group())))
        # and whatever its length or nesting, no detail stays inside such a bracket (round 3e, DR-117)
        text = _unshape(text)
        lost =[c for c in marks if c not in text]
        if lost:                                       # never: each pass keeps what it is handed
            text += "".join(" " + c for c in lost)
        text = _SET_ASIDE.sub(lambda m: kept[ord(m.group()) - 0xF0000], text)
        common = COMMON | self.directory.label_words

        def name(m: re.Match) -> str:
            word = m.group()
            key = fold_key(word)
            # a common word's possessive is that common word ("Monday's meeting"); a name's is still a name
            if key not in common and re.search(r"['’`´][sS]$", word) and fold_key(word[:-2]) in common:
                key = fold_key(word[:-2])
            if _caseless(word):
                # a script without capitals (CJK, Thai, Arabic, Hebrew...) cannot show a name by its
                # first letter: every word of it may be one (round 2, privacy LOW 1)
                return A_PERSON if key not in common else word
            return A_PERSON if word[:1].isupper() and len(key) > 1 and key not in common else word

        text = _OUTSIDER_WORD.sub(name, text)
        return re.sub(rf"{re.escape(A_PERSON)}(?:[ \t'’-]{{1,3}}{re.escape(A_PERSON)})+", A_PERSON, text)

    # --- names ------------------------------------------------------------------------------------

    def _name_for(self, key: str) -> str | None:
        """What a name key shows as: its person's placeholder, "the user", or `[a name]`; None for
        a key that is no one's. A name only an outsider's record gives is `[a name]` (DR-75)."""
        if key not in self.directory.tokens:
            return SHARED_NAME if key in self.directory.shadow else None
        person = self.directory.who_is(key)
        if person is None:
            return SHARED_NAME
        return USER if self.directory.people[person].is_self else self.session.placeholder("person", person)

    def _joined(self, key: str) -> str | None:
        """A name written apart, spaced out or with digits for letters (five letters or more)."""
        for each in (key, key[:-1] if key.endswith("s") else None):
            if each and len(each) >= 5 and (each in self.directory.tokens or each in self.directory.shadow):
                return self._name_for(each)
        return None

    def _names(self, text: str) -> str:
        if self.directory.pattern is None:
            return text

        def spaced(m: _Found, text: str) -> str:
            return self._joined(fold_key(m.folded())) or m.group()

        def mixed(m: _Found, text: str) -> str:
            key = fold_key(m.folded().casefold().translate(_LEET))
            return self._joined(key) or self._joined(fold_key(m.folded()).rstrip("0123456789")) or m.group()

        text = _sub(_SPACED, text, spaced)
        text = _sub(_MIXED, text, mixed)
        # Two words that make a name between them ("Cor isande", "Cori\nsande").
        folded, starts, ends = _folded(text)
        spans, last = [], -1
        for m in _PAIR.finditer(folded):
            pair = m.group("pair")
            begin, end = m.start("pair"), m.start("pair") + len(pair)
            if begin < last:
                continue
            words = re.split(r"[\s.'’_-]+", pair)
            if all(fold_key(w) in self.directory.tokens or fold_key(w) in self.directory.shadow for w in words):
                continue              # both already names: the pattern below finds them
            shown = self._joined(fold_key(pair))
            if shown:
                spans.append((starts[begin], ends[end - 1], shown))
                last = end
        for begin, end, shown in reversed(spans):
            text = text[:begin] + shown + text[end:]
        return self._runs(text)

    def _runs(self, text: str) -> str:
        """Each name or name part the directory knows, as its placeholder; parts written next to
        each other (spaces, a hyphen or an apostrophe between, or a particle of one or two letters
        before an apostrophe as in "O'": nothing else, so a comma or a full stop parts them) are
        one name: one person's parts read as that
        person once, parts of different people (a guessed "Ann Smith" from two shown people's first
        and last names) as `[a name]`, never as two people (stage J, step 0)."""
        folded, starts, ends = _folded(text)
        found = []
        for m in self.directory.pattern.finditer(folded):
            if m.end() == m.start():
                continue
            hit = _Found(m, text, starts, ends)
            if found and hit.start() < found[-1][1]:
                continue
            key = fold_key(hit.folded("name"))
            if key not in self.directory.tokens and not text[hit.start():hit.start() + 1].isupper():
                continue            # only an outsider's name, written in lower case: an ordinary word
            found.append((hit.start(), hit.end(), key, self.directory.who_is(key)))
        runs: list[list] = []
        for each in found:
            if runs and _RUN_JOIN.fullmatch(text[runs[-1][-1][1]:each[0]]):
                runs[-1].append(each)
            else:
                runs.append([each])
        out, last = [], 0
        for run in runs:
            begin, end = run[0][0], run[-1][1]
            out.append(text[last:begin])
            people = {person for *_, person in run}
            if len(run) == 1:
                out.append(self._name_for(run[0][2]) or SHARED_NAME)
            elif len(people) == 1 and None not in people:
                out.append(self._name_for(run[0][2]) or SHARED_NAME)
            else:
                out.append(SHARED_NAME)
            last = end
        out.append(text[last:])
        return "".join(out)


def full_text(value: str | None) -> tuple[str, int]:
    """Record text at full: real names and contact details, credentials removed (PDA-16)."""
    text, n = without_credentials(value or "")
    return text or "", n
