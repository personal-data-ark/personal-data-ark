#!/usr/bin/env python3
"""The corpus-free privacy check.

Looks for personal data by shape, never by a list of known people: real-looking
email addresses, phone numbers outside the reserved fictional ranges, public IP
addresses, user folders that name a person, and keys or tokens by shape. It
refuses a staged `.claude/settings.local*` file by its path. If the environment
variable PDA_PRIVATE_NAMES names a file, the terms in that file are refused
too; that file lives outside the repository and its terms are never printed.
If `git config --bool pda.requireNames` is true, the variable must be set.

Modes:
  privacy_check.py --staged          the staged content of added or changed files (the hook)
  privacy_check.py --tracked         every tracked file in the working tree (CI)
  privacy_check.py PATH [PATH ...]   the given files (directories are walked)
  privacy_check.py --message FILE    a commit message (every line; email addresses
                                     are allowed only on identity trailers in the
                                     trailer block)

A file with no NUL byte and no UTF-16 or UTF-32 byte-order mark is read as UTF-8.
Any other file, unless it is an image or font (its suffix and its format's magic
bytes and header agree: named, not checked), is searched in every candidate
reading (UTF-8; UTF-16 LE and BE from byte 0 and 1; UTF-32 LE and BE from byte 0
to 3), and a finding in any reading counts. If it does not also decode cleanly and
wholly as one UTF-16 or UTF-32 text, it is a finding ("file mixes encodings or is
not text"), unless its path is listed in the committed `.privacy-binary-allow`
file. A file over 5 MB is a finding unless that list names it.
Exit codes: 0 clean, 1 findings, 2 the check could not run.
Standard library only. See CONTRIBUTING.md for the allow marker.
"""

from __future__ import annotations

import argparse
import bisect
import ipaddress
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

NAMES_VARIABLE = "PDA_PRIVATE_NAMES"
REQUIRE_NAMES_SETTING = "pda.requireNames"
ALLOW_MARKER = "privacy-check: allow"
MAX_BYTES = 5 * 1024 * 1024


def refused_path(path: str) -> bool:
    """A local settings file: `.claude/settings.local*`, at any depth, in any case."""
    parts = path.replace("\\", "/").lower().split("/")
    return len(parts) >= 2 and parts[-2] == ".claude" and parts[-1].startswith("settings.local")

# --- email addresses -------------------------------------------------------

# An address is found first, greedily (its domain's labels may hold `_` too), and judged after
# by email_domain(), so text joined to its end (`.com_old`, `.com-x`, `.com.2024`) cannot hide it.
EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9])[A-Za-z0-9][A-Za-z0-9._%+-]*@([A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)+)"
)
_TLD_RE = re.compile(r"[A-Za-z]{2,63}")


def email_domain(found: str) -> str | None:
    """The domain an address found by EMAIL_RE names: up to the last label that starts with
    two or more letters, cut to those letters (`corp.com_old` and `corp.com.2024` name
    `corp.com`). None when no label after the first does (`react@18.3.1` is a version)."""
    labels = found.split(".")
    for i in range(len(labels) - 1, 0, -1):
        m = _TLD_RE.match(labels[i])
        if m:
            return ".".join(labels[:i] + [m.group(0)])
    return None
ALLOWED_EMAIL_DOMAINS = ("example.com", "example.org", "example.net")
ALLOWED_EMAIL_TLDS = ("example", "invalid", "test", "localhost")
# "logo@2x.png" is a file name, not an address. Only suffixes that are not top-level
# domains belong here: `.md`, `.sh`, `.py` and `.map` are real ones, so they are not.
FILE_SUFFIXES = {
    "png", "jpg", "jpeg", "gif", "svg", "webp", "ico", "js", "mjs", "ts", "css", "json",
    "yaml", "yml", "toml", "txt", "ps1", "html", "lock",
}
# In a commit message, email addresses are allowed only on identity trailers in the trailer
# block (the last paragraph, every line of it a `Token: value` trailer, as `git
# interpret-trailers` reads it). See message_email_lines(). git's own `# Author:` and
# `# Committer:` template lines are not excused: the commit-msg hook is given the same file
# whether git wrote the template for an editor or `-m` carried a forged copy of it (which git
# then commits), so the two cannot be told apart.
IDENTITY_TRAILERS = frozenset({
    "co-authored-by", "signed-off-by", "reviewed-by", "acked-by", "tested-by", "reported-by",
})
TRAILER_LINE_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9-]*)[ \t]*:[ \t]*\S")
IDENTITY_VALUE_RE = re.compile(r"^[A-Za-z0-9-]+[ \t]*:[ \t]*[^<>\n]*<[^<>\s]+@[^<>\s]+>\s*$")
SCISSORS_RE = re.compile(r"^# -+ >8 -+\s*$")


def message_email_lines(text: str) -> set[int]:
    """The (1-based) lines of a commit message on which an email address is allowed."""
    lines = text.splitlines()
    scissors = next((i for i, line in enumerate(lines) if SCISSORS_RE.match(line)), None)
    head_end = len(lines) if scissors is None else scissors
    # The trailing run of comment and blank lines before the scissors line (or the end): git's
    # template, if any. No line in it is excused; it only marks where the trailer block ends.
    start = head_end
    while start > 0 and (lines[start - 1].startswith("#") or not lines[start - 1].strip()):
        start -= 1
    allowed: set[int] = set()
    # The trailer block: the last paragraph of what comes before the template block (git
    # ignores comment lines there too), never the first paragraph (the subject), and only
    # when every line of it is a trailer (or a trailer's indented continuation).
    paragraphs: list[list[int]] = [[]]
    for k in range(start):
        if lines[k].startswith("#"):
            continue
        if lines[k].strip():
            paragraphs[-1].append(k)
        elif paragraphs[-1]:
            paragraphs.append([])
    paragraphs = [p for p in paragraphs if p]
    if len(paragraphs) >= 2:
        last = paragraphs[-1]
        if TRAILER_LINE_RE.match(lines[last[0]]) and all(
            TRAILER_LINE_RE.match(lines[k]) or lines[k][:1] in (" ", "\t") for k in last
        ):
            for k in last:
                m = TRAILER_LINE_RE.match(lines[k])
                if m and m.group(1).lower() in IDENTITY_TRAILERS and IDENTITY_VALUE_RE.match(lines[k]):
                    allowed.add(k + 1)
    return allowed


def email_allowed(domain: str) -> bool:
    domain = domain.lower().rstrip(".")
    if domain.endswith("users.noreply.github.com"):
        return False  # a GitHub no-reply address names a real account
    if domain.rsplit(".", 1)[-1] in FILE_SUFFIXES:
        return True
    for allowed in ALLOWED_EMAIL_DOMAINS:
        if domain == allowed or domain.endswith("." + allowed):
            return True
    return domain.rsplit(".", 1)[-1] in ALLOWED_EMAIL_TLDS


# --- phone numbers ---------------------------------------------------------

# North American numbers with separators: (415) 555-0123, 415-555-0123, +1 415.555.0123
NANP_RE = re.compile(
    r"(?<![\w.+-])(?:\+?1[ .-]?)?(\(\d{3}\)|\d{3})[ .-]?(\d{3})[ .-](\d{4})(?![\w-]|\.\d)"
)
# International numbers written with a plus, such as the UK drama number +44 20 7946 0123
INTL_RE = re.compile(r"(?<![\w+])\+\d{1,3}(?:[ .-]?\(?\d{1,5}\)?){1,6}(?![\w-]|\.\d)")
# UK numbers Ofcom reserves for drama, written in national form: 020 7946 0xxx and the like
UK_FICTION = (
    re.compile(r"^44(20)?79460\d{3}$"),
    re.compile(r"^44113496\d{4}$"),
    re.compile(r"^44114496\d{4}$"),
    re.compile(r"^44115496\d{4}$"),
    re.compile(r"^44116496\d{4}$"),
    re.compile(r"^44117496\d{4}$"),
    re.compile(r"^44118496\d{4}$"),
    re.compile(r"^44141496\d{4}$"),
    re.compile(r"^44151496\d{4}$"),
    re.compile(r"^44161496\d{4}$"),
    re.compile(r"^441632960\d{3}$"),
    re.compile(r"^447700900\d{3}$"),
    re.compile(r"^448081570\d{3}$"),
    re.compile(r"^449098790\d{3}$"),
    re.compile(r"^443069990\d{3}$"),
)


def nanp_finding(area: str, exchange: str, line: str) -> bool:
    """True when a North American number looks real (outside 555-0100 to 555-0199)."""
    area = area.strip("()")
    if area[0] in "01" or exchange[0] in "01":
        return False  # not a valid North American number, so not a real one
    if exchange == "555" and 100 <= int(line) <= 199:
        return False  # the fictional range
    return True


def intl_finding(written: str) -> bool:
    """True when a number written with a plus looks real."""
    digits = re.sub(r"\D", "", written)
    if not 8 <= len(digits) <= 15:
        return False
    if digits.startswith("1") and len(digits) == 11:
        return nanp_finding(digits[1:4], digits[4:7], digits[7:])
    if digits.startswith("44"):
        national = digits[2:].lstrip("0")
        if any(p.match("44" + national) for p in UK_FICTION):
            return False
    return True


# --- IP addresses ----------------------------------------------------------

IPV4_RE = re.compile(r"(?<![\w.])(\d{1,3}(?:\.\d{1,3}){3})(?![\w]|\.\d)")
IPV6_RE = re.compile(r"(?<![\w:.])((?:[0-9A-Fa-f]{1,4})?(?::[0-9A-Fa-f]{0,4}){2,7})(?![\w:])")
ALLOWED_NETWORKS = tuple(
    ipaddress.ip_network(n)
    for n in (
        "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16",
        "172.16.0.0/12", "192.0.0.0/24", "192.0.2.0/24", "192.168.0.0/16", "198.18.0.0/15",
        "198.51.100.0/24", "203.0.113.0/24", "224.0.0.0/3",
        "::/128", "::1/128", "fc00::/7", "fe80::/10", "ff00::/8", "2001:db8::/32", "3fff::/20",
    )
)

GLOBAL_UNICAST_V6 = ipaddress.ip_network("2000::/3")  # privacy-check: allow (a range, not an address)


def ip_finding(text: str) -> bool:
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return False
    if ip.version == 6 and text.count(":") < 2:
        return False
    if any(ip in net for net in ALLOWED_NETWORKS if net.version == ip.version):
        return False
    if ip.version == 6:
        if ip.ipv4_mapped is not None:
            return ip_finding(str(ip.ipv4_mapped))
        return ip in GLOBAL_UNICAST_V6 and ip.is_global
    return ip.is_global


# --- user folders ----------------------------------------------------------

USER_PATH_RE = re.compile(
    r"(?:(?<![\w])[A-Za-z]:(?:\\{1,2}|/)Users(?:\\{1,2}|/)"  # C:\Users\name, C:/Users/name, JSON's C:\\Users\\name
    r"|(?<![\w.:/-])/[A-Za-z]/Users/"                          # /c/Users/name (Git Bash)
    r"|(?<![\w.:/-])/mnt/[A-Za-z]/Users/"                      # /mnt/c/Users/name (WSL)
    r"|(?<![\w.:/-])/home/"                                    # /home/name
    r"|(?<![\w.:/-])/Users/)"                                  # /Users/name (macOS)
    r"([^\s\\/\"'`)>\],;]*)",
    re.IGNORECASE,  # Windows and macOS folders are case-insensitive: c:\users\..., /C/USERS/...
)
ALLOWED_USER_NAMES = {
    "", "you", "your-name", "yourname", "your_name", "username", "user", "name", "me",
    "public", "default", "all users", "shared", "runner", "example", "someone",
}


def user_path_finding(name: str) -> bool:
    if not name:
        return False
    if name[0] in "<{[%$*.":
        return False  # a placeholder: <name>, {user}, %USERNAME%, $USER, ${USER}, *, ...
    return name.lower() not in ALLOWED_USER_NAMES


# --- keys and tokens by shape (gitleaks does the rest) ---------------------

TOKEN_PATTERNS = (
    ("private key block", re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY(?: BLOCK)?-----")),
    ("AWS access key", re.compile(r"(?<![A-Z0-9])(?:AKIA|ASIA)[0-9A-Z]{16}(?![A-Z0-9])")),
    ("GitHub token", re.compile(r"(?<!\w)(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})")),
    ("Anthropic key", re.compile(r"(?<!\w)sk-ant-[A-Za-z0-9_-]{20,}")),
    ("OpenAI-style key", re.compile(r"(?<!\w)sk-(?!ant-)(?:proj-)?[A-Za-z0-9_-]{32,}")),
    ("Google API key", re.compile(r"(?<!\w)AIza[0-9A-Za-z_-]{35}")),
    ("Slack token", re.compile(r"(?<!\w)xox[abposr]-[A-Za-z0-9-]{10,}")),
    ("Tailscale key", re.compile(r"(?<!\w)tskey-[a-z]+-[A-Za-z0-9-]{10,}")),
    ("JSON web token", re.compile(r"(?<!\w)eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
)


# --- findings --------------------------------------------------------------

@dataclass
class Finding:
    path: str
    line: int
    kind: str
    shown: str  # what is printed after the kind; never a private term

    def render(self) -> str:
        where = f"{self.path}:{self.line}" if self.line else self.path
        return f"{where}: {self.kind}" + (f": {self.shown}" if self.shown else "")


@dataclass
class PrivateTerm:
    number: int  # the line of the names file that holds it
    pattern: re.Pattern


# A term matches at subword boundaries, ignoring case: at the start or end of the text,
# next to any character that is not a letter or digit (`_` and `-` included), between a
# letter and a digit, and at camelCase transitions (`myTerm`, `TermClient`, `HTTPServer`).
# It never matches inside a longer lowercase word (`seafarers` holds no `fare`), but a
# trailing `s` or `es` is allowed (`Terms`, `TERMES`). A term is cut into pieces at
# non-alphanumerics, at letter-digit joins and at camelCase joins (`Otter Cove`, `R2-D2`,
# `j.doe`, `Route66`); in the text the pieces may be joined by any run of non-alphanumerics,
# line breaks included, or by nothing (`ottercove`, `R2D2`, `jdoe`, `Route 66`). The
# transitions look at ASCII case only.
_ALNUM = r"[^\W_]"
_START = (
    rf"(?:(?<!{_ALNUM})"                 # start of text, or after a non-alphanumeric
    r"|(?<=[a-z0-9])(?=[A-Z])"           # myTerm, v2Term
    r"|(?<=[A-Za-z])(?=[0-9])"           # v2 after a letter
    r"|(?<=[0-9])(?=[A-Za-z])"           # 2term
    r"|(?<=[A-Z])(?=[A-Z][a-z]))"        # HTTPServer: Server
)
_END = (
    rf"(?:(?!{_ALNUM})"                  # end of text, or before a non-alphanumeric
    r"|(?<=[a-z0-9])(?=[A-Z])"           # TermClient
    r"|(?<=[A-Za-z])(?=[0-9])"           # term2
    r"|(?<=[0-9])(?=[A-Za-z])"
    r"|(?<=[A-Z])(?=[A-Z][a-z]))"        # HTTPServer: HTTP
)
_JOIN = r"[\W_]*"
_PLURAL = r"(?i:e?s)?"
_PIECES = re.compile(r"[\W_]+|(?<=[A-Za-z])(?=[0-9])|(?<=[0-9])(?=[A-Za-z])|(?<=[a-z])(?=[A-Z])")


def term_pattern(term: str) -> re.Pattern | None:
    pieces = [p for p in _PIECES.split(term) if p]
    if not pieces:
        return None
    body = _JOIN.join(f"(?i:{re.escape(p)})" for p in pieces)
    return re.compile(_START + body + _PLURAL + _END)


def load_private_terms(text: str) -> list[PrivateTerm]:
    terms = []
    for number, raw in enumerate(text.splitlines(), start=1):
        term = raw.strip()
        if not term or term.startswith("#"):
            continue
        pattern = term_pattern(term)
        if pattern is not None:
            terms.append(PrivateTerm(number, pattern))
    return terms


def line_starts(text: str) -> list[int]:
    """The offset at which each line starts, with lines as str.splitlines() counts them."""
    starts, offset = [], 0
    for line in text.splitlines(keepends=True):
        starts.append(offset)
        offset += len(line)
    return starts or [0]


class Checker:
    def __init__(self, terms: list[PrivateTerm], check_email: bool = True, message: bool = False):
        self.terms = terms
        self.check_email = check_email
        self.message = message  # a commit message: email allowed only where message_email_lines says

    def term_hits(self, text: str) -> list[int]:
        return [t.number for t in self.terms if t.pattern.search(text)]

    def shown_path(self, path: str) -> str:
        return "<a file whose path holds a private term>" if self.term_hits(path) else path

    def check_path(self, path: str) -> list[Finding]:
        findings = []
        shown = self.shown_path(path)
        if refused_path(path):
            findings.append(Finding(shown, 0, "this file is local settings and is never committed", ""))
        for number in self.term_hits(path):
            findings.append(Finding(shown, 0, f"private term in the file's path (#{number} in the names file)", ""))
        return findings

    def check_text(self, path: str, text: str) -> list[Finding]:
        findings = []
        shown_path = self.shown_path(path)
        # Private terms: a pass over the whole text, so a term split across lines is found;
        # the finding names the line where the match starts.
        starts = line_starts(text)
        term_lines = set()
        for term in self.terms:
            for m in term.pattern.finditer(text):
                term_lines.add((bisect.bisect_right(starts, m.start()), term.number))
        for lineno, number in sorted(term_lines):
            findings.append(Finding(shown_path, lineno, f"private term (#{number} in the names file)", ""))
        email_lines = message_email_lines(text) if self.message else set()
        for lineno, line in enumerate(text.splitlines(), start=1):
            if ALLOW_MARKER in line:
                continue
            for kind, match in self.pattern_hits(line, email_ok=lineno in email_lines):
                shown = match
                if self.term_hits(match):
                    shown = "(match withheld: it holds a private term)"
                findings.append(Finding(shown_path, lineno, kind, shown))
        findings.sort(key=lambda f: f.line)
        return findings

    def check_readings(self, path: str, decoded: Decoded) -> list[Finding]:
        """Findings in the file's one text (or, when it is not one, its UTF-8 reading), then
        those found only in another candidate reading, each named with the reading it came from
        (its line is a line of that reading)."""
        if decoded.text is not None:
            findings = self.check_text(path, decoded.text)
            skip = None
        else:
            findings = self.check_text(path, decoded.readings[0][1])
            skip = decoded.readings[0][0]
        seen = {(f.kind, f.shown) for f in findings}
        for name, text in decoded.readings:
            if name == skip:
                continue
            for f in self.check_text(path, text):
                if (f.kind, f.shown) not in seen:
                    seen.add((f.kind, f.shown))
                    findings.append(Finding(f.path, f.line, f"{f.kind} (in the file read as {name})", f.shown))
        return findings

    def pattern_hits(self, line: str, email_ok: bool = False):
        if self.check_email and not email_ok:
            for m in EMAIL_RE.finditer(line):
                domain = email_domain(m.group(1))
                if domain is not None and not email_allowed(domain):
                    yield "real-looking email address", m.group(0)
        nanp_spans = []
        for m in NANP_RE.finditer(line):
            nanp_spans.append(m.span())
            if nanp_finding(m.group(1), m.group(2), m.group(3)):
                yield "phone number outside the fictional range", m.group(0)
        for m in INTL_RE.finditer(line):
            if any(a < m.end() and m.start() < b for a, b in nanp_spans):
                continue  # already judged as a North American number
            if intl_finding(m.group(0)):
                yield "phone number outside the fictional range", m.group(0).strip()
        for m in IPV4_RE.finditer(line):
            if ip_finding(m.group(1)):
                yield "public IP address", m.group(1)
        for m in IPV6_RE.finditer(line):
            if ip_finding(m.group(1)):
                yield "public IP address", m.group(1)
        for m in USER_PATH_RE.finditer(line):
            if user_path_finding(m.group(1)):
                yield "user folder naming a person", m.group(0)
        for kind, pattern in TOKEN_PATTERNS:
            for m in pattern.finditer(line):
                yield f"{kind} by shape", m.group(0)[:12] + "..."


# --- reading files ---------------------------------------------------------

BOMS = (  # longest first: the UTF-32 LE mark starts with the UTF-16 LE one
    (b"\xff\xfe\x00\x00", "utf-32-le"),
    (b"\x00\x00\xfe\xff", "utf-32-be"),
    (b"\xef\xbb\xbf", "utf-8"),
    (b"\xff\xfe", "utf-16-le"),
    (b"\xfe\xff", "utf-16-be"),
)


WIDE_BOMS = tuple((bom, encoding) for bom, encoding in BOMS if encoding != "utf-8")
_ASCII_ALNUM = frozenset(b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz")
_CONTROLS_ALLOWED = frozenset("\t\n\r\f")


def _plain_wide_text(text: str, encoding: str) -> bool:
    """True when a strict UTF-16 or UTF-32 decoding is plausibly one text: no NUL, no control
    character but tab, line feed, carriage return and form feed, no noncharacter, no byte-order
    mark after the start (a join), and, for UTF-16, no character whose two bytes are both ASCII
    letters or digits, which is what UTF-8 (ASCII) text looks like read as UTF-16. That last
    rule also turns away most CJK text written in UTF-16: a known limit (re-save it as UTF-8)."""
    utf16 = encoding.startswith("utf-16")
    for ch in text:
        o = ord(ch)
        if o < 0x20 or 0x7F <= o < 0xA0:
            if ch not in _CONTROLS_ALLOWED:
                return False
        elif o == 0xFEFF or 0xFDD0 <= o <= 0xFDEF or (o & 0xFFFE) == 0xFFFE:
            return False
        elif utf16 and o < 0x10000 and (o >> 8) in _ASCII_ALNUM and (o & 0xFF) in _ASCII_ALNUM:
            return False
    return True


def whole_reading(data: bytes) -> tuple[str, str] | None:
    """(the encoding, the text) when the whole file decodes cleanly as one of UTF-16 or UTF-32,
    with or without a byte-order mark; else None. When more than one would do, the one with the
    most ASCII characters wins (ASCII text in UTF-16 BE also decodes as UTF-16 LE)."""
    options = [(encoding, len(bom)) for bom, encoding in WIDE_BOMS if data.startswith(bom)]
    if not options:
        options = [(e, 0) for e in ("utf-32-le", "utf-32-be", "utf-16-le", "utf-16-be")]
    best: tuple[int, str, str] | None = None
    for encoding, skip in options:
        try:
            text = data[skip:].decode(encoding)
        except UnicodeDecodeError:
            continue
        if not _plain_wide_text(text, encoding):
            continue
        score = sum(1 for ch in text if ord(ch) < 0x80)
        if best is None or score > best[0]:
            best = (score, encoding, text)
    return None if best is None else (best[1], best[2])


def candidate_readings(data: bytes) -> list[tuple[str, str]]:
    """Every way the file could be text, as (a name, the text), each decoded with replacement:
    UTF-8; UTF-16 LE and BE from byte 0 and from byte 1; UTF-32 LE and BE from bytes 0 to 3.
    A finding in any of them counts, so text in one encoding cannot hide behind another."""
    readings = [("UTF-8", data.decode("utf-8", errors="replace"))]
    for encoding in ("utf-16-le", "utf-16-be"):
        for offset in (0, 1):
            readings.append((f"{encoding.upper()} from byte {offset}",
                             data[offset:].decode(encoding, errors="replace")))
    if len(data) >= 4:
        for encoding in ("utf-32-le", "utf-32-be"):
            for offset in range(4):
                readings.append((f"{encoding.upper()} from byte {offset}",
                                 data[offset:].decode(encoding, errors="replace")))
    return readings


@dataclass
class Decoded:
    text: str | None  # the file as one text; None when it is not one (binary, or mixed encodings)
    encoding: str = "utf-8"
    # Every candidate reading, for a file that holds a NUL byte or starts with a UTF-16 or
    # UTF-32 byte-order mark; empty for a plain UTF-8 file.
    readings: list[tuple[str, str]] = field(default_factory=list)


def decode_text(data: bytes) -> Decoded:
    """The file as one text (None when it is not), and, for a file with a NUL byte or a
    UTF-16 or UTF-32 byte-order mark, every candidate reading of it."""
    wide = any(data.startswith(bom) for bom, _ in WIDE_BOMS)
    if b"\x00" not in data and not wide:
        skip = 3 if data.startswith(b"\xef\xbb\xbf") else 0
        return Decoded(data[skip:].decode("utf-8", errors="replace"))
    whole = whole_reading(data)
    readings = candidate_readings(data)
    if whole is None:
        return Decoded(None, readings=readings)
    return Decoded(whole[1], encoding=whole[0], readings=readings)


def decode(data: bytes) -> str | None:
    """The file as one text, or None when it is not (binary, or mixed encodings)."""
    return decode_text(data).text


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


# A file judged binary cannot be checked. It is a finding, unless it is one of these binary
# asset types (its suffix, and its format's magic bytes at the start: a suffix alone is not
# enough) or its repository path is listed in the committed BINARY_ALLOW_FILE. `.pdf` is not
# here on purpose: a PDF carries text, metadata and names. Text inside an image's or a font's
# own metadata (EXIF, a PNG tEXt chunk, a font's name table) is not read: a known limit.
# Short tags that text could start with (`BM`, `true`, `OTTO`) are not enough on their own:
# the header behind them must hold together too.
_SFNT_TAGS = (b"\x00\x01\x00\x00", b"OTTO", b"true", b"typ1")
_BMP_DIB_SIZES = frozenset({12, 40, 52, 56, 108, 124})


def _iso_brand(data: bytes, brands: tuple[bytes, ...]) -> bool:
    return data[4:8] == b"ftyp" and data[8:12] in brands


def _bmp(data: bytes) -> bool:
    """`BM`, a file size field equal to the real size, and a known DIB header size."""
    if len(data) < 26 or not data.startswith(b"BM"):
        return False
    size = int.from_bytes(data[2:6], "little")
    dib = int.from_bytes(data[14:18], "little")
    return size == len(data) and dib in _BMP_DIB_SIZES


def _sfnt_directory(data: bytes, base: int) -> bool:
    """A TrueType or OpenType table directory at `base`: a known tag, 1 to 64 tables, and every
    table record's tag printable and its offset and length inside the file."""
    if data[base:base + 4] not in _SFNT_TAGS or len(data) < base + 12:
        return False
    tables = int.from_bytes(data[base + 4:base + 6], "big")
    if not 1 <= tables <= 64 or len(data) < base + 12 + 16 * tables:
        return False
    for k in range(tables):
        record = data[base + 12 + 16 * k:base + 28 + 16 * k]
        if not all(0x20 <= b <= 0x7E for b in record[:4]):
            return False
        offset = int.from_bytes(record[8:12], "big")
        length = int.from_bytes(record[12:16], "big")
        if offset < base + 12 + 16 * tables or offset + length > len(data):
            return False
    return True


def _font(data: bytes) -> bool:
    """A TrueType or OpenType font, or a collection (`ttcf`) of 1 to 64 of them."""
    if data.startswith(b"ttcf"):
        if len(data) < 12:
            return False
        fonts = int.from_bytes(data[8:12], "big")
        if not 1 <= fonts <= 64 or len(data) < 12 + 4 * fonts:
            return False
        return all(_sfnt_directory(data, int.from_bytes(data[12 + 4 * k:16 + 4 * k], "big"))
                   for k in range(fonts))
    return _sfnt_directory(data, 0)


BINARY_ASSET_MAGIC = {
    ".png": lambda d: d.startswith(b"\x89PNG\r\n\x1a\n"),
    ".jpg": lambda d: d.startswith(b"\xff\xd8\xff"),
    ".jpeg": lambda d: d.startswith(b"\xff\xd8\xff"),
    ".gif": lambda d: d.startswith((b"GIF87a", b"GIF89a")),
    ".webp": lambda d: d.startswith(b"RIFF") and d[8:12] == b"WEBP",
    ".avif": lambda d: _iso_brand(d, (b"avif", b"avis", b"mif1", b"msf1")),
    ".bmp": _bmp,
    ".ico": lambda d: d.startswith(b"\x00\x00\x01\x00"),
    ".woff": lambda d: d.startswith(b"wOFF"),
    ".woff2": lambda d: d.startswith(b"wOF2"),
    ".ttf": _font,
    ".otf": _font,
}
BINARY_ASSET_SUFFIXES = frozenset(BINARY_ASSET_MAGIC)
BINARY_ALLOW_FILE = ".privacy-binary-allow"


@dataclass
class Source:
    path: str            # as shown (repository-relative in --staged and --tracked)
    data: bytes          # at most MAX_BYTES
    rel: str | None      # the repository-relative path, for the binary allow list
    truncated: bool = False  # larger than MAX_BYTES: refused unless the allow list names it


def parse_binary_allow(text: str) -> set[str]:
    """One repository-relative path per line; `#` comments and blank lines ignored."""
    paths = set()
    for raw in text.splitlines():
        line = raw.strip().replace("\\", "/")
        if line and not line.startswith("#"):
            paths.add(line[2:] if line.startswith("./") else line)
    return paths


def read_capped(path: Path) -> tuple[bytes, bool]:
    with path.open("rb") as handle:
        data = handle.read(MAX_BYTES + 1)
    return data[:MAX_BYTES], len(data) > MAX_BYTES


def staged_files() -> tuple[list[Source], set[str]]:
    names = git("diff", "--cached", "--name-only", "--diff-filter=ACMRT", "-z").split(b"\x00")
    files = []
    for raw in names:
        if raw:
            name = raw.decode("utf-8", errors="replace")
            data = git("show", ":" + name)
            files.append(Source(name, data[:MAX_BYTES], name, len(data) > MAX_BYTES))
    try:
        allow = parse_binary_allow(git("show", ":" + BINARY_ALLOW_FILE).decode("utf-8", errors="replace"))
    except subprocess.CalledProcessError:
        allow = set()  # not in the index: nothing is allowed
    return files, allow


def tracked_files() -> tuple[list[Source], set[str]]:
    root = Path(git("rev-parse", "--show-toplevel").decode().strip())
    files, allow = [], set()
    for raw in git("ls-files", "-z").split(b"\x00"):
        if raw:
            name = raw.decode("utf-8", errors="replace")
            p = root / name
            if p.is_file():
                data, truncated = read_capped(p)
                files.append(Source(name, data, name, truncated))
                if name == BINARY_ALLOW_FILE:
                    allow = parse_binary_allow(p.read_text(encoding="utf-8", errors="replace"))
    return files, allow


def repository_root() -> Path | None:
    try:
        return Path(git("rev-parse", "--show-toplevel").decode().strip()).resolve()
    except (subprocess.CalledProcessError, OSError):
        return None


def given_files(paths: list[str]) -> tuple[list[Source], set[str]]:
    root = repository_root()
    allow = set()
    if root is not None and (root / BINARY_ALLOW_FILE).is_file():
        allow = parse_binary_allow((root / BINARY_ALLOW_FILE).read_text(encoding="utf-8", errors="replace"))

    def source(p: Path) -> Source:
        rel = None
        if root is not None:
            try:
                rel = p.resolve().relative_to(root).as_posix()
            except ValueError:
                rel = None
        data, truncated = read_capped(p)
        return Source(p.as_posix(), data, rel, truncated)

    files = []
    for given in paths:
        p = Path(given)
        if p.is_dir():
            for sub in sorted(p.rglob("*")):
                if sub.is_file() and ".git" not in sub.parts:
                    files.append(source(sub))
        elif p.is_file():
            files.append(source(p))
        else:
            raise FileNotFoundError(given)
    return files, allow


def listed(source: Source, allow: set[str]) -> bool:
    """The file's repository path is in the committed BINARY_ALLOW_FILE."""
    return source.rel is not None and source.rel in allow


def asset_magic_ok(source: Source) -> bool:
    """An image or font whose start is its format's magic bytes (and, for the short tags, a
    header that holds together): named, not checked."""
    magic = BINARY_ASSET_MAGIC.get(Path(source.path).suffix.lower())
    return magic is not None and magic(source.data)


def names_required() -> bool:
    """True when `git config --bool pda.requireNames` is true (the maintainer's setting).

    Unset: False. A value git cannot read as a boolean: RuntimeError, so the check refuses
    rather than running on the patterns alone."""
    try:
        result = subprocess.run(["git", "config", "--bool", REQUIRE_NAMES_SETTING],
                                capture_output=True, text=True)
    except OSError:
        return False  # no git, so no setting
    value = result.stdout.strip()
    if result.returncode == 0 and value in ("true", "false"):
        return value == "true"
    if result.returncode == 1 and not value:
        return False  # unset
    raise RuntimeError(f"git config {REQUIRE_NAMES_SETTING} holds a value git cannot read as true or false")


def read_names_file() -> tuple[list[PrivateTerm], str]:
    """The private terms, and the line that says what was read. Never names the file's path."""
    required = names_required()
    location = os.environ.get(NAMES_VARIABLE, "").strip()
    if not location:
        if required:
            raise RuntimeError(
                f"{NAMES_VARIABLE} is not set, and git config {REQUIRE_NAMES_SETTING} says it must be"
            )
        return [], f"privacy check: {NAMES_VARIABLE} is not set; the patterns alone ran"
    try:
        text = Path(location).read_text(encoding="utf-8-sig")
    except OSError:
        raise RuntimeError(f"{NAMES_VARIABLE} is set but the file it names cannot be read")
    terms = load_private_terms(text)
    if required and not terms:
        raise RuntimeError(
            f"the file named by {NAMES_VARIABLE} holds no terms, and git config {REQUIRE_NAMES_SETTING} says it must be used"
        )
    return terms, f"privacy check: read the private names file named by {NAMES_VARIABLE} ({len(terms)} terms)"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The corpus-free privacy check.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--staged", action="store_true", help="check the staged files (the pre-commit hook)")
    mode.add_argument("--tracked", action="store_true", help="check every tracked file (CI)")
    mode.add_argument("--message", metavar="FILE", help="check a commit message file")
    parser.add_argument("paths", nargs="*", help="files or folders to check")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    if not (args.staged or args.tracked or args.message or args.paths):
        parser.error("give --staged, --tracked, --message FILE or paths")

    try:
        terms, said = read_names_file()
    except RuntimeError as exc:
        print(f"privacy check: {exc}; refused", file=sys.stderr)
        return 2
    print(said)

    # A commit message is checked line by line, comment lines too: with `-m`,
    # `--cleanup=verbatim` or another core.commentChar they are committed.
    checker = Checker(terms, message=bool(args.message))
    allow: set[str] = set()
    try:
        if args.message:
            data, truncated = read_capped(Path(args.message))
            files = [Source("(commit message)", data, None, truncated)]
        elif args.staged:
            files, allow = staged_files()
        elif args.tracked:
            files, allow = tracked_files()
        else:
            files, allow = given_files(args.paths)
    except (subprocess.CalledProcessError, OSError) as exc:
        print(f"privacy check: could not read the files to check ({type(exc).__name__}); refused", file=sys.stderr)
        return 2

    findings: list[Finding] = []
    skipped: list[str] = []   # assets with their magic, or listed files too large: named, not checked
    searched: list[str] = []  # listed files that are not one text: every reading searched
    megabytes = MAX_BYTES // (1024 * 1024)
    for source in files:
        shown = checker.shown_path(source.path)
        if not args.message:
            findings.extend(checker.check_path(source.path))
        if source.truncated:
            # Only the start could be read, so the file is not checked at all: refused, unless
            # the committed allow list names it.
            if not args.message and listed(source, allow):
                print(f"{shown}: larger than {megabytes} MB, on the allow list, not checked")
                skipped.append(shown)
            else:
                findings.append(Finding(
                    shown, 0, f"larger than {megabytes} MB, not checked",
                    f"refused: split it, or list its path in {BINARY_ALLOW_FILE} after a review"))
            continue
        decoded = decode_text(source.data)
        if not decoded.readings:  # plain UTF-8: no NUL byte and no UTF-16 or UTF-32 mark
            findings.extend(checker.check_text(source.path, decoded.text))
            continue
        if not args.message and asset_magic_ok(source):
            print(f"{shown}: binary file on the allow list, not checked")
            skipped.append(shown)
            continue
        # A NUL byte or a wide byte-order mark: every candidate reading is searched, so a
        # finding in any encoding counts, whether or not the file is one text.
        findings.extend(checker.check_readings(source.path, decoded))
        if decoded.text is None:
            if not args.message and listed(source, allow):
                print(f"{shown}: binary file on the allow list, searched in every reading")
                searched.append(shown)
            else:
                suffix = Path(source.path).suffix.lower()
                why = (f"its suffix is {suffix} but it does not start as a {suffix[1:].upper()} file does"
                       if suffix in BINARY_ASSET_SUFFIXES and not args.message else
                       "it holds NUL bytes or a UTF-16/UTF-32 mark but does not read wholly as one "
                       "UTF-16 or UTF-32 text; re-save it as "
                       f"UTF-8, or (a reviewed binary) list its path in {BINARY_ALLOW_FILE}")
                findings.append(Finding(shown, 0, "file mixes encodings or is not text", f"refused: {why}"))

    for f in findings:
        print(f.render())
    not_checked = ""
    if skipped:
        not_checked = f" ({len(skipped)} file(s) on the allow list not checked)"
    if searched:
        not_checked += f" ({len(searched)} listed binary file(s) searched in every reading, not read as one text)"
    if findings:
        print(
            f"privacy check: {len(findings)} finding(s) in {len(files)} file(s){not_checked}; refused. "
            "Use made-up values (see CONTRIBUTING.md); never put a private term back."
        )
        return 1
    if not_checked:
        print(f"privacy check: no findings in {len(files)} file(s){not_checked}")
    else:
        print(f"privacy check: {len(files)} file(s) clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())
