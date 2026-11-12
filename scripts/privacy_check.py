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
                                     are allowed only on trailer lines)

Text is read as UTF-8, or as UTF-16 or UTF-32 when a byte-order mark or the
pattern of NUL bytes says so; a file still judged binary is named and skipped.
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
from dataclasses import dataclass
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

EMAIL_RE = re.compile(
    r"(?<![\w.%+-])[A-Za-z0-9][A-Za-z0-9._%+-]*@((?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,63})(?![\w-])"
)
ALLOWED_EMAIL_DOMAINS = ("example.com", "example.org", "example.net")
ALLOWED_EMAIL_TLDS = ("example", "invalid", "test", "localhost")
# "logo@2x.png" is a file name, not an address. Only suffixes that are not top-level
# domains belong here: `.md`, `.sh`, `.py` and `.map` are real ones, so they are not.
FILE_SUFFIXES = {
    "png", "jpg", "jpeg", "gif", "svg", "webp", "ico", "js", "mjs", "ts", "css", "json",
    "yaml", "yml", "toml", "txt", "ps1", "html", "lock",
}
# A git trailer, or git's own identity comment line: `Co-Authored-By: Name <address>`,
# `Signed-off-by: ...`, `# Author: ...`. Email addresses are allowed on these lines only.
TRAILER_RE = re.compile(r"^(?:[^\w\s]\s*)?[A-Za-z][A-Za-z0-9-]*:\s*[^<>\n]*<[^<>\s]+@[^<>\s]+>\s*$")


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
# It never matches inside a longer lowercase word (`seafarers` holds no `fare`). The words of
# a term are joined by any run of non-alphanumerics, line breaks included, or by a camelCase
# transition with nothing between (`SomeTerm`). The transitions look at ASCII case only.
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
_JOIN = r"(?:[\W_]+|(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z]))"


def term_pattern(term: str) -> re.Pattern | None:
    words = [w for w in re.split(r"[\W_]+", term) if w]
    if not words:
        return None
    body = _JOIN.join(f"(?i:{re.escape(w)})" for w in words)
    return re.compile(_START + body + _END)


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
    def __init__(self, terms: list[PrivateTerm], check_email: bool = True, trailers_may_hold_email: bool = False):
        self.terms = terms
        self.check_email = check_email
        self.trailers_may_hold_email = trailers_may_hold_email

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
        for lineno, line in enumerate(text.splitlines(), start=1):
            if ALLOW_MARKER in line:
                continue
            for kind, match in self.pattern_hits(line):
                shown = match
                if self.term_hits(match):
                    shown = "(match withheld: it holds a private term)"
                findings.append(Finding(shown_path, lineno, kind, shown))
        findings.sort(key=lambda f: f.line)
        return findings

    def pattern_hits(self, line: str):
        if self.check_email and not (self.trailers_may_hold_email and TRAILER_RE.match(line)):
            for m in EMAIL_RE.finditer(line):
                if not email_allowed(m.group(1)):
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


def utf16_without_bom(sample: bytes) -> str | None:
    """'utf-16-le' or 'utf-16-be' when the NULs fall on one side of each byte pair, as in
    mostly-ASCII UTF-16 text (Windows PowerShell 5.1 writes that with `>`); else None."""
    if len(sample) < 4:
        return None
    even, odd = sample[0::2], sample[1::2]
    even_nuls, odd_nuls = even.count(0), odd.count(0)
    if odd_nuls >= 0.4 * len(odd) and even_nuls <= 0.02 * len(even):
        return "utf-16-le"
    if even_nuls >= 0.4 * len(even) and odd_nuls <= 0.02 * len(odd):
        return "utf-16-be"
    return None


def decode(data: bytes) -> str | None:
    """The file as text, or None when it is binary."""
    for bom, encoding in BOMS:
        if data.startswith(bom):
            return data[len(bom):].decode(encoding, errors="replace")
    sample = data[:8192]
    if b"\x00" not in sample:
        return data.decode("utf-8", errors="replace")
    encoding = utf16_without_bom(sample)
    if encoding is not None:
        text = data.decode(encoding, errors="replace")
        if "\x00" not in text[:4096]:
            return text
    return None  # binary


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def staged_files() -> list[tuple[str, bytes]]:
    names = git("diff", "--cached", "--name-only", "--diff-filter=ACMRT", "-z").split(b"\x00")
    files = []
    for raw in names:
        if raw:
            name = raw.decode("utf-8", errors="replace")
            files.append((name, git("show", ":" + name)))
    return files


def tracked_files() -> list[tuple[str, bytes]]:
    root = Path(git("rev-parse", "--show-toplevel").decode().strip())
    files = []
    for raw in git("ls-files", "-z").split(b"\x00"):
        if raw:
            name = raw.decode("utf-8", errors="replace")
            p = root / name
            if p.is_file():
                files.append((name, p.read_bytes()[:MAX_BYTES]))
    return files


def given_files(paths: list[str]) -> list[tuple[str, bytes]]:
    files = []
    for given in paths:
        p = Path(given)
        if p.is_dir():
            for sub in sorted(p.rglob("*")):
                if sub.is_file() and ".git" not in sub.parts:
                    files.append((sub.as_posix(), sub.read_bytes()[:MAX_BYTES]))
        elif p.is_file():
            files.append((p.as_posix(), p.read_bytes()[:MAX_BYTES]))
        else:
            raise FileNotFoundError(given)
    return files


def names_required() -> bool:
    """True when `git config --bool pda.requireNames` is true (the maintainer's setting)."""
    try:
        result = subprocess.run(["git", "config", "--bool", REQUIRE_NAMES_SETTING],
                                capture_output=True, text=True)
    except OSError:
        return False
    return result.returncode == 0 and result.stdout.strip() == "true"


def read_names_file() -> tuple[list[PrivateTerm], str]:
    """The private terms, and the line that says what was read. Never names the file's path."""
    location = os.environ.get(NAMES_VARIABLE, "").strip()
    if not location:
        if names_required():
            raise RuntimeError(
                f"{NAMES_VARIABLE} is not set, and git config {REQUIRE_NAMES_SETTING} says it must be"
            )
        return [], f"privacy check: {NAMES_VARIABLE} is not set; the patterns alone ran"
    try:
        text = Path(location).read_text(encoding="utf-8-sig")
    except OSError:
        raise RuntimeError(f"{NAMES_VARIABLE} is set but the file it names cannot be read")
    terms = load_private_terms(text)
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
    checker = Checker(terms, trailers_may_hold_email=bool(args.message))
    try:
        if args.message:
            files = [("(commit message)", Path(args.message).read_bytes())]
        elif args.staged:
            files = staged_files()
        elif args.tracked:
            files = tracked_files()
        else:
            files = given_files(args.paths)
    except (subprocess.CalledProcessError, OSError) as exc:
        print(f"privacy check: could not read the files to check ({type(exc).__name__}); refused", file=sys.stderr)
        return 2

    findings: list[Finding] = []
    for path, data in files:
        if not args.message:
            findings.extend(checker.check_path(path))
        text = decode(data)
        if text is None:
            print(f"{checker.shown_path(path)}: binary file, not checked")
        else:
            findings.extend(checker.check_text(path, text))

    for f in findings:
        print(f.render())
    if findings:
        print(
            f"privacy check: {len(findings)} finding(s) in {len(files)} file(s); refused. "
            "Use made-up values (see CONTRIBUTING.md); never put a private term back."
        )
        return 1
    print(f"privacy check: {len(files)} file(s) clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())
