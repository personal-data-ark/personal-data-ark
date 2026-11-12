"""The privacy check's patterns, its private terms and its modes."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from conftest import SCRIPT, j


def kinds(pc, line, terms=(), check_email=True, trailers=False):
    checker = pc.Checker(list(terms), check_email=check_email, trailers_may_hold_email=trailers)
    return [f.kind for f in checker.check_text("doc.md", line)]


# --- email addresses -------------------------------------------------------

@pytest.mark.parametrize("address", [
    j("ada", "@example.com"), j("ops", "@mail.example.org"), j("x", "@example.net"),
    j("bo", "@shop.example"), j("cy", "@nowhere.invalid"), j("di", "@lab.test"),
    j("ed", "@box.localhost"),
])
def test_allowed_email_domains_pass(pc, address):
    assert kinds(pc, f"Write to {address} for help.") == []


@pytest.mark.parametrize("address", [
    j("dana.whitfield", "@", "gmail", ".com"),
    j("j.ortiz+news", "@", "corp-mail", ".co.uk"),
    j("12345678+someone", "@users.noreply", ".github.com"),
    j("someone", "@example", ".com.au"),
])
def test_real_looking_email_is_refused(pc, address):
    assert kinds(pc, f"Contact: {address}") == ["real-looking email address"]


def test_email_lookalikes_pass(pc):
    line = j("icon", "@2x.png, @pytest.fixture, react", "@18.3.1, user", "@localhost")
    assert kinds(pc, line) == []


@pytest.mark.parametrize("address", [
    j("someone", "@company", ".md"), j("someone", "@company", ".sh"), j("someone", "@company", ".py"),
    j("someone", "@company", ".map"),
])
def test_email_on_a_country_domain_that_is_also_a_file_suffix_is_refused(pc, address):
    assert kinds(pc, f"Mail {address}") == ["real-looking email address"]


@pytest.mark.parametrize("name", ["logo@2x.png", "icon@3x.webp", "hero@1.5x.jpg", "bundle@main.js", "app@v2.css"])
def test_asset_names_with_an_at_pass(pc, name):
    assert kinds(pc, f"see {name}") == []


@pytest.mark.parametrize("line", [
    j("Co-Authored-By: A Bot <bot", "@", "vendor", ".com>"),
    j("Signed-off-by: Dana Whitfield <dana", "@", "corp-mail", ".co.uk>"),
    j("# Author:    Dana Whitfield <dana", "@", "corp-mail", ".co.uk>"),
])
def test_message_mode_allows_email_on_trailer_lines(pc, line):
    assert kinds(pc, line, trailers=True) == []
    assert kinds(pc, line) == ["real-looking email address"]  # outside a message, refused


@pytest.mark.parametrize("line", [
    j("Thanks to dana", "@", "corp-mail", ".co.uk for the fix"),
    j("# reach me at dana", "@", "corp-mail", ".co.uk"),
    j("Reviewed: dana", "@", "corp-mail", ".co.uk"),
    j("Co-Authored-By: A Bot <bot", "@", "vendor", ".com> and dana", "@", "corp-mail", ".co.uk"),
])
def test_message_mode_refuses_email_elsewhere(pc, line):
    assert "real-looking email address" in kinds(pc, line, trailers=True)


# --- phone numbers ---------------------------------------------------------

@pytest.mark.parametrize("phone", [
    j("(415) ", "555-0142"), j("415-555-", "0199"), j("+1 212 555 ", "0100"),
    j("+44 20 ", "7946 0321"), j("+44 77", "00 900123"),
])
def test_fictional_phone_ranges_pass(pc, phone):
    assert kinds(pc, f"Call {phone} today.") == []


@pytest.mark.parametrize("phone", [
    j("(415) 867-", "5309"), j("415.867.", "5309"), j("+1 646 ", "867 5309"),
    j("+49 30 ", "2945 1187"), j("+44 20 ", "3318 7744"), j("+33 1 42 68 ", "53 00"),
])
def test_real_looking_phone_is_refused(pc, phone):
    assert kinds(pc, f"Call {phone} today.") == ["phone number outside the fictional range"]


@pytest.mark.parametrize("line", [
    "Released 2026-11-11 at 14:30:05, build 2026.11.11.1",
    "version 3.12.10, port 8080, ports 5432-5440",
    "sha 4f9c2b7e1a8d3c6b5e0f9a2d7c4b1e8f3a6d9c2b",
    "uuid 123e4567-e89b-12d3-a456-426614174000",
    "lines 120-1500 and 1-800 items, ISBN 978-0-306-40615-7",
    "timestamp 1731340800.123, amount 1,234,567.89",
    "a 10-digit id 4155550123456 inside a longer number",
])
def test_numbers_that_are_not_phones_pass(pc, line):
    assert kinds(pc, line) == []


# --- IP addresses ----------------------------------------------------------

@pytest.mark.parametrize("ip", [
    "10.1.2.3", "172.20.0.5", "192.168.1.20", "127.0.0.1", "169.254.10.1", "100.100.5.6",
    "192.0.2.10", "198.51.100.7", "203.0.113.99", "0.0.0.0", "255.255.255.0",
    "::1", "fe80::1", "fd12:3456::7", "2001:db8::42",
])
def test_private_and_documentation_addresses_pass(pc, ip):
    assert kinds(pc, f"listen on {ip} only") == []


@pytest.mark.parametrize("ip", [j("8.8", ".4.4"), j("151.101", ".1.69"), j("2606:4700", "::1111")])
def test_public_ip_is_refused(pc, ip):
    assert kinds(pc, f"connect to {ip} now") == ["public IP address"]


def test_dotted_numbers_that_are_not_addresses_pass(pc):
    line = "OID 1.3.6.1.4.1.311 and 999.1.1.1 and v1.2.3.4 and 12:30:45 and std::vector and a[1::2]"
    assert kinds(pc, line) == []


# --- user folders ----------------------------------------------------------

@pytest.mark.parametrize("path", [
    r"C:\Users\<name>\code", r"C:\Users\you\code", r"C:\Users\USERNAME\x", r"C:\Users\%USERNAME%\x",
    "/c/Users/<name>/x", "/home/<name>/x", "/Users/you/x", "/home/runner/work", "%USERPROFILE%\\x",
    "https://example.com/home/about", r"C:\Users\...\x", "/home/...",
])
def test_placeholder_user_folders_pass(pc, path):
    assert kinds(pc, f"cd {path}") == []


@pytest.mark.parametrize("path", [
    j("C:", "\\Users\\", "dwhitfield", "\\code"), j("C:", "/Users/", "dwhitfield"),
    j("C:", "\\\\Users\\\\", "dwhitfield"), j("/c", "/Users/", "dwhitfield/x"),
    j("/home", "/dwhitfield", "/x"), j("/Users", "/dwhitfield", "/x"), j("/mnt/c", "/Users/", "dw/x"),
])
def test_user_folder_naming_a_person_is_refused(pc, path):
    assert kinds(pc, f"cd {path}") == ["user folder naming a person"]


@pytest.mark.parametrize("path", [
    j("c:", "\\users\\", "dwhitfield", "\\code"), j("C:", "\\USERS\\", "dwhitfield"),
    j("c:", "\\\\users\\\\", "dwhitfield"), j("c:", "/uSeRs/", "dwhitfield"),
    j("/c", "/users/", "dwhitfield/x"), j("/C", "/USERS/", "dwhitfield"), j("/mnt/c", "/users/", "dw/x"),
    j("/HOME", "/dwhitfield"), j("/users", "/dwhitfield", "/x"),
])
def test_user_folder_in_any_case_is_refused(pc, path):
    assert kinds(pc, f"cd {path}") == ["user folder naming a person"]


@pytest.mark.parametrize("path", [
    "c:\\users\\<name>\\x", "C:\\USERS\\YOU\\x", "/c/users/USERNAME/x", "c:\\users\\Public\\x",
    "/HOME/Runner/x", "C:\\USERS\\%USERNAME%",
])
def test_placeholder_user_folders_in_any_case_pass(pc, path):
    assert kinds(pc, f"cd {path}") == []


# --- keys and tokens by shape ----------------------------------------------

@pytest.mark.parametrize("token", [
    j("-----BEGIN ", "RSA PRIVATE", " KEY-----"),
    j("AKIA", "Z7QX3MLPRW2NB4KD"),
    j("gh", "p_", "Zq8xW3vL0pR7tY2uI9oK4mN6bV1cX5zA8sD3"),
    j("sk-", "ant-", "api03-Zq8xW3vL0pR7tY2uI9oK"),
    j("AI", "za", "SyZq8xW3vL0pR7tY2uI9oK4mN6bV1cX5zAq"),
    j("tskey", "-auth-", "k" + "x" * 16),
    j("eyJ", "hbGciOiJIUzI1NiJ9", ".eyJ", "zdWIiOiIxMjM0NTYifQ", ".", "Zq8xW3vL0pR7tY2uI9oK"),
])
def test_token_shapes_are_refused(pc, token):
    found = kinds(pc, f"key = {token}")
    assert len(found) == 1 and found[0].endswith("by shape")


def test_token_finding_does_not_print_the_whole_token(pc):
    token = j("gh", "p_", "Zq8xW3vL0pR7tY2uI9oK4mN6bV1cX5zA8sD3")
    shown = pc.Checker([]).check_text("a.txt", token)[0].render()
    assert token not in shown


# --- the allow marker ------------------------------------------------------

def test_allow_marker_keeps_a_pattern_on_purpose(pc):
    line = j("resolver ", "8.8", ".4.4  # privacy-check: allow (a public DNS example)")
    assert kinds(pc, line) == []
    assert kinds(pc, line.split("#")[0]) == ["public IP address"]


def test_allow_marker_never_allows_a_private_term(pc):
    terms = pc.load_private_terms("Quillfeather\n")
    assert kinds(pc, "Quillfeather  # privacy-check: allow", terms) == ["private term (#1 in the names file)"]


# --- private terms ---------------------------------------------------------

def test_names_file_format(pc):
    terms = pc.load_private_terms("# a comment\n\n  Quillfeather  \nMarrowby Hall\n# Not this\n")
    assert [t.number for t in terms] == [3, 4]


@pytest.mark.parametrize("line,hit", [
    ("met QUILLFEATHER at noon", True),
    ("(quillfeather)", True),
    ("Quillfeathers are birds", False),
    ("supquillfeather", False),
    ("lunch at marrowby   hall", True),
    ("Marrowby alone", False),
])
def test_private_terms_match_whole_words_ignoring_case(pc, line, hit):
    terms = pc.load_private_terms("Quillfeather\nMarrowby Hall\n")
    assert bool(kinds(pc, line, terms)) is hit


# A made-up names file for subword matching: a one-word term, a two-word term, a short
# term that sits inside ordinary words, and an all-capitals acronym.
SUBWORD_NAMES = "Brindle\nOtter Cove\nfare\nQRX\n"


@pytest.mark.parametrize("line,number", [
    ("brindle_pg = connect()", 1),            # snake_case
    ("class BrindleClient:", 1),               # camelCase: Upper after the term
    ("myBrindle = 1", 1),                      # camelCase: lower then Upper
    ("BRINDLE_HOST", 1),                       # constant
    ("x-brindle-y", 1),                        # kebab-case
    ("brindle2 and v2Brindle", 1),             # letters and digits
    ("path/to/brindle.md", 1),
    ("Otter-Cove", 2), ("Otter_Cove", 2), ("otter.cove", 2), ("OtterCove", 2), ("OTTERCove", 2),
    ("otterCoveClient", 2), ("Otter --- Cove", 2),
    ("Fare_table", 3), ("FareCard", 3), ("airFare", 3), ("FARE", 3),
    ("QRXServer", 4), ("theQRX", 4), ("qrx_port", 4),
])
def test_private_terms_match_at_subword_boundaries(pc, line, number):
    terms = pc.load_private_terms(SUBWORD_NAMES)
    assert kinds(pc, line, terms) == [f"private term (#{number} in the names file)"]


@pytest.mark.parametrize("line", [
    "seafarers welfare farewell", "brindled cattle", "unbrindle", "ottercove", "Otterly Covered",
    "Fares", "faren", "qrxs", "aqrx", "Wayfarer", "affare",
])
def test_private_terms_never_match_inside_a_longer_lowercase_word(pc, line):
    terms = pc.load_private_terms(SUBWORD_NAMES)
    assert kinds(pc, line, terms) == []


def test_multi_word_term_across_a_line_break_reports_its_first_line(pc):
    terms = pc.load_private_terms(SUBWORD_NAMES)
    text = "first line\nwe sailed to Otter\n  Cove at dawn\nlast line\n"
    findings = pc.Checker(terms).check_text("notes.md", text)
    assert [f.render() for f in findings] == ["notes.md:2: private term (#2 in the names file)"]


def test_multi_word_term_across_markup_and_lines(pc):
    terms = pc.load_private_terms(SUBWORD_NAMES)
    text = "| otter |\n| --- |\n| cove |\n"
    assert [f.line for f in pc.Checker(terms).check_text("t.md", text)] == [1]


def test_term_in_names_file_with_punctuation_matches_its_words(pc):
    terms = pc.load_private_terms("Otter-Cove\n")
    assert kinds(pc, "Otter Cove", terms) == ["private term (#1 in the names file)"]


def test_private_term_in_a_match_is_withheld(pc):
    terms = pc.load_private_terms("quillfeather\n")
    line = j("mail quillfeather", "@", "gmail", ".com")
    rendered = [f.render() for f in pc.Checker(terms).check_text("a.md", line)]
    assert all("quillfeather" not in r.lower() for r in rendered)
    assert any("withheld" in r for r in rendered)


def test_private_term_in_a_path_is_withheld(pc):
    terms = pc.load_private_terms("Quillfeather\n")
    checker = pc.Checker(terms)
    findings = checker.check_path("notes/quillfeather.md") + checker.check_text("notes/quillfeather.md", j("x 8.8", ".8.8"))
    assert findings
    assert all("quillfeather" not in f.render().lower() for f in findings)


def test_private_term_in_a_path_by_subword(pc):
    checker = pc.Checker(pc.load_private_terms(SUBWORD_NAMES))
    assert checker.check_path("src/brindle_client.py")
    assert checker.check_path("src/BrindleClient.ts")
    assert not checker.check_path("src/brindled.py")


# --- the local settings file -------------------------------------------------

@pytest.mark.parametrize("path", [
    ".claude/settings.local.json", "sub/.claude/settings.local.json", ".Claude/Settings.Local.json",
    ".CLAUDE/SETTINGS.LOCAL.JSON", ".claude/settings.local.json.bak", "a/b/c/.claude/settings.local",
    ".claude\\settings.local.yaml",
])
def test_refused_path(pc, path):
    found = pc.Checker([]).check_path(path)
    assert [f.kind for f in found] == ["this file is local settings and is never committed"]


@pytest.mark.parametrize("path", [
    ".claude/settings.json", "claude/settings.local.json", ".claude/local.settings.json",
    ".claude/sub/settings.local.json", "settings.local.json", "my.claude/settings.local.json",
])
def test_paths_that_are_not_local_settings_pass(pc, path):
    assert pc.Checker([]).check_path(path) == []


# --- reading files -----------------------------------------------------------

def user_path_line():
    return j("keep it in C:", "\\Users\\", "dwhitfield", "\\ark\r\n")


@pytest.mark.parametrize("encoding,bom", [
    ("utf-16-le", b"\xff\xfe"), ("utf-16-be", b"\xfe\xff"), ("utf-16-le", b""), ("utf-16-be", b""),
    ("utf-32-le", b"\xff\xfe\x00\x00"), ("utf-32-be", b"\x00\x00\xfe\xff"), ("utf-8", b"\xef\xbb\xbf"),
])
def test_utf16_and_utf32_text_is_read(pc, encoding, bom):
    data = bom + ("first line\r\n" + user_path_line()).encode(encoding)
    text = pc.decode(data)
    assert text is not None
    assert [f.render() for f in pc.Checker([]).check_text("out.txt", text)][0].startswith(
        "out.txt:2: user folder naming a person")


def test_binary_data_stays_binary(pc):
    assert pc.decode(bytes(range(256)) * 4) is None
    assert pc.decode(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + bytes(64)) is None


def test_staged_mode_includes_type_changes(pc, monkeypatch):
    calls = []

    def fake_git(*args):
        calls.append(args)
        return b""

    monkeypatch.setattr(pc, "git", fake_git)
    pc.staged_files()
    assert "--diff-filter=ACMRT" in calls[0]


# --- the command line ------------------------------------------------------

def run(args, env_names=None, cwd=None, tmp=None):
    """Run the check as a program, outside any git repository unless `cwd` says otherwise."""
    env = {k: v for k, v in os.environ.items() if k != "PDA_PRIVATE_NAMES"}
    if env_names is not None:
        env["PDA_PRIVATE_NAMES"] = str(env_names)
    if cwd is None and tmp is not None:
        cwd = tmp
        env["GIT_CEILING_DIRECTORIES"] = str(tmp.parent)
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, env=env, cwd=cwd)


def test_cli_given_paths_clean_and_unset_variable(tmp_path):
    doc = tmp_path / "doc.md"
    doc.write_text(j("Mail ada", "@example.com or call (415) 555-0142.\n"), encoding="utf-8")
    result = run([str(doc)], tmp=tmp_path)
    assert result.returncode == 0
    assert "PDA_PRIVATE_NAMES is not set; the patterns alone ran" in result.stdout


def test_cli_reports_private_term_without_printing_it(tmp_path, names_file):
    doc = tmp_path / "doc.md"
    doc.write_text("first line\nDinner at Marrowby Hall.\n", encoding="utf-8")
    result = run([str(doc)], env_names=names_file, tmp=tmp_path)
    assert result.returncode == 1
    assert "read the private names file named by PDA_PRIVATE_NAMES (2 terms)" in result.stdout
    assert "doc.md:2: private term (#4 in the names file)" in result.stdout
    assert "marrowby" not in (result.stdout + result.stderr).lower()
    assert str(names_file) not in result.stdout + result.stderr


def test_cli_names_file_unreadable_fails_closed(tmp_path):
    doc = tmp_path / "doc.md"
    doc.write_text("nothing\n", encoding="utf-8")
    missing = tmp_path / "secret-folder" / "names.txt"
    result = run([str(doc)], env_names=missing, tmp=tmp_path)
    assert result.returncode == 2
    assert "secret-folder" not in result.stdout + result.stderr


def git_repo(path, *config):
    path.mkdir()
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    for key, value in config:
        subprocess.run(["git", "-C", str(path), "config", key, value], check=True)
    (path / "doc.md").write_text("nothing personal\n", encoding="utf-8")
    return path


def test_cli_require_names_setting_refuses_without_the_variable(tmp_path, names_file):
    repo = git_repo(tmp_path / "maintainer", ("pda.requireNames", "true"))
    result = run(["doc.md"], cwd=repo)
    assert result.returncode == 2
    assert "PDA_PRIVATE_NAMES is not set, and git config pda.requireNames says it must be" in result.stderr
    result = run(["doc.md"], cwd=repo, env_names=names_file)
    assert result.returncode == 0 and "(2 terms)" in result.stdout


@pytest.mark.parametrize("value", [None, "false"])
def test_cli_without_the_require_names_setting_runs_the_patterns_alone(tmp_path, value):
    repo = git_repo(tmp_path / "stranger", *([("pda.requireNames", value)] if value else []))
    result = run(["doc.md"], cwd=repo)
    assert result.returncode == 0 and "the patterns alone ran" in result.stdout


def test_cli_walks_folders_and_names_binary_files(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "blob.bin").write_bytes(b"\x00\x01\x02\x03" + j("8.8", ".8.8").encode() + bytes(range(256)))
    (tmp_path / "sub" / "a.txt").write_text(j("dns ", "8.8", ".8.8\n"), encoding="utf-8")
    result = run([str(tmp_path)], tmp=tmp_path)
    assert result.returncode == 1
    assert "a.txt:1: public IP address" in result.stdout
    assert "blob.bin: binary file, not checked" in result.stdout
    assert "blob.bin:1" not in result.stdout


def test_cli_refuses_a_utf16_file_holding_a_user_path(tmp_path):
    # what Windows PowerShell 5.1's `>` writes: UTF-16 LE with a byte-order mark
    (tmp_path / "out.txt").write_bytes(b"\xff\xfe" + user_path_line().encode("utf-16-le"))
    result = run([str(tmp_path / "out.txt")], tmp=tmp_path)
    assert result.returncode == 1
    assert "out.txt:1: user folder naming a person" in result.stdout


def test_cli_message_mode(tmp_path, names_file):
    msg = tmp_path / "COMMIT_EDITMSG"
    msg.write_text(j("Add docs\n\n# Please enter the commit message.\nCo-Authored-By: Bot <b", "@", "vendor", ".com>\n"))
    assert run(["--message", str(msg)], env_names=names_file, tmp=tmp_path).returncode == 0
    msg.write_text("Notes for Quillfeather\n")
    result = run(["--message", str(msg)], env_names=names_file, tmp=tmp_path)
    assert result.returncode == 1 and "quillfeather" not in result.stdout.lower()


def test_cli_message_mode_checks_comment_lines(tmp_path, names_file):
    # with -m, --cleanup=verbatim or another core.commentChar, a '#' line is committed
    msg = tmp_path / "COMMIT_EDITMSG"
    msg.write_text("Add docs\n\n# Quillfeather in a comment line\n")
    result = run(["--message", str(msg)], env_names=names_file, tmp=tmp_path)
    assert result.returncode == 1
    assert "(commit message):3: private term (#3 in the names file)" in result.stdout
    msg.write_text(j("Add docs\n\n# ask dana", "@", "corp-mail", ".co.uk\n"))
    result = run(["--message", str(msg)], tmp=tmp_path)
    assert result.returncode == 1 and "real-looking email address" in result.stdout


def test_cli_needs_a_mode(tmp_path):
    assert run([], tmp=tmp_path).returncode == 2
