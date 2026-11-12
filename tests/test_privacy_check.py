"""The privacy check's patterns, its private terms and its modes."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from conftest import SCRIPT, j


def kinds(pc, line, terms=(), check_email=True, message=False):
    checker = pc.Checker(list(terms), check_email=check_email, message=message)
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


@pytest.mark.parametrize("before", ["-", "+", "_", "x_", "(", "--to=", "%"])
def test_email_right_after_punctuation_is_refused(pc, before):
    assert kinds(pc, f"cc {before}" + j("bob", "@", "gmail", ".com")) == ["real-looking email address"]


@pytest.mark.parametrize("address", [
    j("alice", "@", "corp-mail", ".com_old"), j("alice", "@", "corp-mail", ".com-x"),
    j("alice", "@", "corp-mail", ".com.2024"), j("alice", "@", "corp-mail", ".co.uk_bak"),
    j("alice", "@", "corp_mail", ".com"),
])
def test_text_joined_to_an_address_does_not_hide_it(pc, address):
    assert kinds(pc, f"old contact {address} here") == ["real-looking email address"]


@pytest.mark.parametrize("line", [
    j("ada", "@example.com_old"), j("ada", "@example.org-x"), "pkg@1.2.3-beta.4", "react@18.3.1_x",
    j("logo", "@2x.png_old"),
])
def test_text_joined_to_an_allowed_address_or_a_version_passes(pc, line):
    assert kinds(pc, f"see {line}") == []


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


def addr(name="dana"):
    return j(name, "@", "corp-mail", ".co.uk")


GIT_TEMPLATE = (
    "# Please enter the commit message for your changes. Lines starting\n"
    "# with '#' will be ignored, and an empty message aborts the commit.\n"
    "#\n"
    "# On branch main\n"
)
# What git adds to its template when the author or committer differs from the configured one.
GIT_TEMPLATE_WITH_IDENTITY = GIT_TEMPLATE.replace(
    "#\n# On branch", "#\n# Author:    Dana Whitfield <{a}>\n# Committer: Dana Whitfield <{a}>\n#\n# On branch")


@pytest.mark.parametrize("message", [
    "Add docs\n\nCo-Authored-By: A Bot <{a}>\n",
    "Add docs\n\nThe body says why.\n\nSigned-off-by: Dana Whitfield <{a}>\nreviewed-by: Bo Ng <{a}>\n",
    "Add docs\n\nRefs: #12\nACKED-BY: Bo Ng <{a}>\nTested-by: Bo Ng <{a}>\nReported-by: Cy <{a}>\n",
    "Add docs\n\nCo-Authored-By: A Bot <{a}>\n\n" + GIT_TEMPLATE,
    "Add docs\n\nCo-Authored-By: A Bot <{a}>\n\n# ------------------------ >8 ------------------------\n"
    "# Do not modify or remove the line above.\ndiff --git a/x b/x\n",
])
def test_message_mode_allows_email_on_identity_trailers_and_git_lines(pc, message):
    text = message.format(a=addr())
    assert kinds(pc, text, message=True) == []
    assert "real-looking email address" in kinds(pc, text)  # outside a message, refused


@pytest.mark.parametrize("message", [
    "Thanks to {a} for the fix\n",                                        # a body line
    "Add docs\n\n# reach me at {a}\n",                                  # a comment line that is not git's
    "Add docs\n\nReviewed: {a}\n",                                      # not the Name <address> shape
    "Add docs\n\nCo-Authored-By: A Bot <{a}> and {a}\n",                # more after the address
    "Co-Authored-By: A Bot <{a}>\n",                                      # the subject is never a trailer
    "Add docs\n\nCo-Authored-By: A Bot <{a}>\n\nThe body comes after.\n",  # a trailer-shaped body line
    "Add docs\n\nCo-Authored-By: A Bot <{a}>\nand a plain line\n",     # a paragraph that is not all trailers
    "Add docs\n\nContact: Dana Whitfield <{a}>\n",                      # a trailer, not an identity one
    "Add docs\n\nSome body text.\nContact: Dana Whitfield <{a}>\n\nSigned-off-by: Bo <b@example.com>\n",
    "Add docs\n\n# Author:    Dana Whitfield <{a}>\n",                  # git's line outside git's template
    "Add docs\n\n" + GIT_TEMPLATE + "\nAfter the template: Signed-off-by: Bo <{a}>\n",
    # git's Author and Committer lines are never excused: a real template and a forged one
    # (`git commit -m S -m "# Please enter the commit message..."`, which git commits) look the same
    "Add docs\n\n" + GIT_TEMPLATE_WITH_IDENTITY,
    "Add docs\n\nCo-Authored-By: A Bot <{a}>\n\n" + GIT_TEMPLATE_WITH_IDENTITY,
    "S\n\n# Please enter the commit message\n# Author: X <{a}>\n",
    "Add docs\n\n# ------------------------ >8 ------------------------\n"
    "# Do not modify or remove the line above.\n# Author:    Dana <{a}>\ndiff --git a/x b/x\n",
])
def test_message_mode_refuses_email_elsewhere(pc, message):
    assert "real-looking email address" in kinds(pc, message.format(a=addr()), message=True)


def test_message_email_lines_names_only_the_allowed_lines(pc):
    text = j("Add docs\n\nBody.\n\nRefs: #1\nSigned-off-by: Bo <", addr(), ">\n")
    assert pc.message_email_lines(text) == {6}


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
    ("Quillfeathers are birds", True),
    ("Quillfeathery birds", False),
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
    ("ottercove", 2), ("OTTERCOVE", 2), ("ottercoves", 2),     # run together
    ("Brindles", 1), ("BRINDLES", 1), ("brindlees", 1), ("BrindlesClient", 1),  # a plural
    ("Fare_table", 3), ("FareCard", 3), ("airFare", 3), ("FARE", 3), ("Fares", 3),
    ("QRXServer", 4), ("theQRX", 4), ("qrx_port", 4), ("qrxs", 4),
])
def test_private_terms_match_at_subword_boundaries(pc, line, number):
    terms = pc.load_private_terms(SUBWORD_NAMES)
    assert kinds(pc, line, terms) == [f"private term (#{number} in the names file)"]


@pytest.mark.parametrize("line", [
    "seafarers welfare farewell", "brindled cattle", "unbrindle", "Otterly Covered", "otter",
    "faren", "aqrx", "Wayfarer", "affare", "brindlesque", "fareses", "qrxess", "sea otters cover",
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


# Joined forms: letters and digits, and `.`, `-`, `_` inside a term, are optional either way.
JOINED_NAMES = "Route 66\nR2D2\nj.doe\nK-9 Unit\n"


@pytest.mark.parametrize("line,number", [
    ("Route 66", 1), ("Route66", 1), ("route-66", 1), ("ROUTE_66", 1), ("Route66s", 1),
    ("R2D2", 2), ("R2-D2", 2), ("r2.d2", 2), ("R2_D2", 2), ("r2d2s", 2),
    ("j.doe", 3), ("jdoe", 3), ("J-Doe", 3), ("JDOE", 3), ("j_does", 3),
    ("K-9 Unit", 4), ("K9Unit", 4), ("k9unit", 4), ("k_9_units", 4),
])
def test_private_terms_match_joined_forms(pc, line, number):
    terms = pc.load_private_terms(JOINED_NAMES)
    assert kinds(pc, line, terms) == [f"private term (#{number} in the names file)"]


@pytest.mark.parametrize("line", ["Route 67", "router66", "R2D3", "ar2d2", "jdoex", "majdoe", "K-9 Unity"])
def test_joined_forms_keep_the_word_boundaries(pc, line):
    assert kinds(pc, line, pc.load_private_terms(JOINED_NAMES)) == []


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
    ("utf-32-le", b""), ("utf-32-be", b""),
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


def test_staged_mode_checks_a_real_type_change(tmp_path):
    # A file turned into a symbolic link is a type change (T). The link is staged with
    # `git update-index --cacheinfo 120000,...`, which needs no symlink support from the
    # file system, so this runs on Windows too; the link's target is what the check reads.
    repo = git_repo(tmp_path / "typechange")
    ident = ["-c", "user.name=T", "-c", "user.email=t@example.com"]

    def git_in(*args, data=None):
        return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, input=data)

    git_in("add", "doc.md")
    git_in(*ident, "commit", "-q", "-m", "Add doc")
    target = j("C:", "/Users/", "dwhitfield", "/notes.md")
    blob = git_in("hash-object", "-w", "--stdin", data=target.encode()).stdout.decode().strip()
    git_in("update-index", "--cacheinfo", f"120000,{blob},doc.md")
    status = git_in("diff", "--cached", "--name-status").stdout.decode()
    assert status.startswith("T\tdoc.md"), status
    result = run(["--staged"], cwd=repo)
    assert result.returncode == 1
    assert "doc.md:1: user folder naming a person" in result.stdout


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


@pytest.mark.parametrize("value", ["maybe", "2x", "yes please"])
def test_cli_require_names_setting_that_is_not_a_boolean_refuses(tmp_path, names_file, value):
    repo = git_repo(tmp_path / "badvalue", ("pda.requireNames", value))
    for names in (None, names_file):
        result = run(["doc.md"], cwd=repo, env_names=names)
        assert result.returncode == 2
        assert "pda.requireNames holds a value git cannot read as true or false" in result.stderr


def test_cli_require_names_setting_refuses_an_empty_names_file(tmp_path):
    repo = git_repo(tmp_path / "emptynames", ("pda.requireNames", "yes"))
    empty = tmp_path / "empty_names.txt"
    empty.write_text("# only a comment\n\n", encoding="utf-8")
    result = run(["doc.md"], cwd=repo, env_names=empty)
    assert result.returncode == 2
    assert "holds no terms" in result.stderr
    empty.write_text("Quillfeather\n", encoding="utf-8")
    assert run(["doc.md"], cwd=repo, env_names=empty).returncode == 0


@pytest.mark.parametrize("value", [None, "false", "no", "0"])
def test_cli_without_the_require_names_setting_runs_the_patterns_alone(tmp_path, value):
    repo = git_repo(tmp_path / "stranger", *([("pda.requireNames", value)] if value else []))
    result = run(["doc.md"], cwd=repo)
    assert result.returncode == 0 and "the patterns alone ran" in result.stdout


BINARY = b"\x00\x01\x02\x03" + bytes(range(256))


def test_cli_walks_folders_and_refuses_binary_files(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "blob.bin").write_bytes(BINARY[:4] + j("8.8", ".8.8").encode() + BINARY)
    (tmp_path / "sub" / "a.txt").write_text(j("dns ", "8.8", ".8.8\n"), encoding="utf-8")
    result = run([str(tmp_path)], tmp=tmp_path)
    assert result.returncode == 1
    assert "a.txt:1: public IP address" in result.stdout
    assert "blob.bin: file mixes encodings or is not text: refused" in result.stdout
    assert "blob.bin:1: public IP address" in result.stdout  # its UTF-8 reading is searched too


@pytest.mark.parametrize("name", ["report.pdf", "data.bin", "archive.zip", "noext"])
def test_cli_binary_file_alone_is_a_finding(tmp_path, name):
    (tmp_path / name).write_bytes(BINARY)
    result = run([str(tmp_path / name)], tmp=tmp_path)
    assert result.returncode == 1
    assert "clean" not in result.stdout
    assert f"{name}: file mixes encodings or is not text: refused" in result.stdout


def bmp(body=BINARY):
    """A BMP header that holds together: its size field is the file's size, its DIB header 40."""
    size = 14 + 40 + len(body)
    return (b"BM" + size.to_bytes(4, "little") + bytes(4) + (54).to_bytes(4, "little")
            + (40).to_bytes(4, "little") + bytes(36) + body)


def sfnt(tag, body=BINARY):
    """A font with one table whose record points inside the file."""
    head = tag + (1).to_bytes(2, "big") + bytes(6)
    record = b"head" + bytes(4) + (12 + 16).to_bytes(4, "big") + len(body).to_bytes(4, "big")
    return head + record + body


MAGIC = {
    "logo.png": b"\x89PNG\r\n\x1a\n", "photo.JPG": b"\xff\xd8\xff\xe0", "anim.gif": b"GIF89a",
    "pic.webp": b"RIFF\x10\x00\x00\x00WEBP", "pic.avif": b"\x00\x00\x00\x1cftypavif",
    "favicon.ico": b"\x00\x00\x01\x00", "font.woff": b"wOFF", "font.woff2": b"wOF2",
}
WHOLE_ASSETS = {"pic.bmp": bmp(), "font.ttf": sfnt(b"\x00\x01\x00\x00"), "font.otf": sfnt(b"OTTO"),
                "true.ttf": sfnt(b"true")}


def asset_bytes(name):
    return WHOLE_ASSETS[name] if name in WHOLE_ASSETS else MAGIC[name] + BINARY


@pytest.mark.parametrize("name", sorted(MAGIC) + sorted(WHOLE_ASSETS))
def test_cli_binary_asset_types_are_named_not_refused(tmp_path, name):
    (tmp_path / name).write_bytes(asset_bytes(name))
    result = run([str(tmp_path / name)], tmp=tmp_path)
    assert result.returncode == 0
    assert f"{name}: binary file on the allow list, not checked" in result.stdout
    assert "1 file(s) on the allow list not checked" in result.stdout
    assert "file(s) clean" not in result.stdout


@pytest.mark.parametrize("name,data", [
    ("pic.bmp", b"BM" + j(" notes: mail dana", "@", "corp-mail", ".co.uk\n").encode("utf-16-le")),
    ("pic.bmp", b"BM" + bytes(64)),                                  # no header behind the tag
    ("pic.bmp", bmp()[:-1]),                                         # its size field is wrong
    ("font.ttf", b"true" + j(" story: ask dana", "@", "corp-mail", ".co.uk\n").encode("utf-16-le")),
    ("font.ttf", b"true" + bytes(64)),                               # no tables
    ("font.otf", b"OTTO" + (1).to_bytes(2, "big") + bytes(6) + b"head" + bytes(4)
     + (10_000).to_bytes(4, "big") + bytes(4) + BINARY),             # a table outside the file
    ("font.ttf", b"typ1 then text\x00" + "and UTF-16 after".encode("utf-16-le")),
])
def test_cli_a_short_asset_tag_without_its_header_is_refused(tmp_path, name, data):
    (tmp_path / name).write_bytes(data)
    result = run([str(tmp_path / name)], tmp=tmp_path)
    assert result.returncode == 1
    assert "on the allow list" not in result.stdout
    assert f"{name}: file mixes encodings or is not text: refused: its suffix is" in result.stdout
    if b"\x00@\x00" in data:
        assert "real-looking email address" in result.stdout


def test_a_text_file_starting_like_a_bmp_or_a_font_is_checked_as_text(tmp_path):
    (tmp_path / "pic.bmp").write_text(j("BM 4 notes: mail dana", "@", "corp-mail", ".co.uk\n"), encoding="utf-8")
    (tmp_path / "font.ttf").write_text(j("true, call ", "dana", "@", "corp-mail", ".co.uk\n"), encoding="utf-8")
    result = run([str(tmp_path)], tmp=tmp_path)
    assert result.returncode == 1
    assert "pic.bmp:1: real-looking email address" in result.stdout
    assert "font.ttf:1: real-looking email address" in result.stdout


@pytest.mark.parametrize("name", sorted(MAGIC) + sorted(WHOLE_ASSETS))
def test_cli_an_asset_suffix_without_its_magic_bytes_is_refused(tmp_path, name):
    (tmp_path / name).write_bytes(BINARY)
    result = run([str(tmp_path / name)], tmp=tmp_path)
    assert result.returncode == 1
    assert f"{name}: file mixes encodings or is not text: refused: its suffix is" in result.stdout


def test_cli_a_text_file_named_like_an_image_with_one_nul_is_refused(tmp_path):
    text = j("notes for later\nmail dana", "@", "corp-mail", ".co.uk\n").encode() + b"\x00\n"
    (tmp_path / "notes.png").write_bytes(text)
    result = run([str(tmp_path / "notes.png")], tmp=tmp_path)
    assert result.returncode == 1
    assert "notes.png: file mixes encodings or is not text: refused: its suffix is .png but it does not start" in result.stdout
    assert "notes.png:2: real-looking email address" in result.stdout
    assert "on the allow list" not in result.stdout


def test_cli_binary_allow_file_in_given_paths_mode(tmp_path):
    repo = git_repo(tmp_path / "withallow")
    (repo / "fixtures").mkdir()
    (repo / "fixtures" / "sample.bin").write_bytes(BINARY)
    (repo / "fixtures" / "other.bin").write_bytes(BINARY)
    (repo / ".privacy-binary-allow").write_text("# reviewed binaries\nfixtures/sample.bin\n", encoding="utf-8")
    result = run(["fixtures"], cwd=repo)
    assert result.returncode == 1
    assert "fixtures/sample.bin: binary file on the allow list, searched in every reading" in result.stdout
    assert "fixtures/other.bin: file mixes encodings or is not text: refused" in result.stdout


def test_cli_binary_allow_file_in_staged_mode_is_read_from_the_index(tmp_path):
    repo = git_repo(tmp_path / "stagedallow")
    (repo / "sample.bin").write_bytes(BINARY)
    (repo / ".privacy-binary-allow").write_text("sample.bin\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "sample.bin"], check=True)
    result = run(["--staged"], cwd=repo)
    assert result.returncode == 1  # the allow file is not staged, so it does not count
    subprocess.run(["git", "-C", str(repo), "add", ".privacy-binary-allow"], check=True)
    result = run(["--staged"], cwd=repo)
    assert result.returncode == 0
    assert "sample.bin: binary file on the allow list, searched in every reading" in result.stdout


def test_cli_a_file_over_the_size_limit_is_refused_unless_listed(tmp_path, pc):
    repo = git_repo(tmp_path / "large")
    big = b"x" * (pc.MAX_BYTES - 10) + j("\nmail dana", "@", "corp-mail", ".co.uk\n").encode()
    (repo / "big.txt").write_bytes(big)
    result = run(["big.txt"], cwd=repo)
    assert result.returncode == 1
    assert "big.txt: larger than 5 MB, not checked: refused" in result.stdout
    (repo / ".privacy-binary-allow").write_text("big.txt\n", encoding="utf-8")
    result = run(["big.txt"], cwd=repo)
    assert result.returncode == 0
    assert "big.txt: larger than 5 MB, on the allow list, not checked" in result.stdout
    assert "1 file(s) on the allow list not checked" in result.stdout


def test_cli_a_file_at_the_size_limit_is_checked_whole(tmp_path, pc):
    tail = j("\nmail dana", "@", "corp-mail", ".co.uk\n").encode()
    (tmp_path / "edge.txt").write_bytes(b"x" * (pc.MAX_BYTES - len(tail)) + tail)
    result = run([str(tmp_path / "edge.txt")], tmp=tmp_path)
    assert result.returncode == 1 and "edge.txt:2: real-looking email address" in result.stdout


def test_cli_binary_commit_message_is_refused(tmp_path):
    msg = tmp_path / "COMMIT_EDITMSG"
    msg.write_bytes(BINARY)
    result = run(["--message", str(msg)], tmp=tmp_path)
    assert result.returncode == 1 and "file mixes encodings or is not text" in result.stdout


def test_cli_refuses_a_utf16_file_holding_a_user_path(tmp_path):
    # what Windows PowerShell 5.1's `>` writes: UTF-16 LE with a byte-order mark
    (tmp_path / "out.txt").write_bytes(b"\xff\xfe" + user_path_line().encode("utf-16-le"))
    result = run([str(tmp_path / "out.txt")], tmp=tmp_path)
    assert result.returncode == 1
    assert "out.txt:1: user folder naming a person" in result.stdout


def mixed_file(encoding, bom=b""):
    """9,000 bytes of ASCII text (UTF-8), then lines appended in UTF-16, as PowerShell 5.1's
    `>>` does to a UTF-8 file."""
    head = ("plain line of notes\n" * 450).encode("utf-8")
    assert len(head) >= 9000
    tail = j("met Marrowby Hall\nmail dana", "@", "corp-mail", ".co.uk\n").encode(encoding)
    return head, bom + tail


@pytest.mark.parametrize("encoding,bom", [("utf-16-le", b""), ("utf-16-le", b"\xff\xfe"), ("utf-16-be", b""),
                                          ("utf-16-be", b"\xfe\xff")])
def test_cli_a_file_turning_into_utf16_after_9000_bytes_is_read_both_ways(tmp_path, names_file, encoding, bom):
    head, tail = mixed_file(encoding, bom)
    (tmp_path / "log.txt").write_bytes(head + tail)
    result = run([str(tmp_path / "log.txt")], env_names=names_file, tmp=tmp_path)
    assert result.returncode == 1
    assert "log.txt: file mixes encodings or is not text: refused" in result.stdout
    assert "private term (#4 in the names file) (in the file read as UTF-16-" in result.stdout
    assert "real-looking email address (in the file read as UTF-16-" in result.stdout


def test_a_file_turning_into_utf16_is_mixed_even_when_clean(pc):
    head = ("plain line of notes\n" * 450).encode("utf-8")
    decoded = pc.decode_text(head + "nothing here\n".encode("utf-16-le"))
    assert decoded.text is None
    assert any(text.endswith("nothing here\n") for _, text in decoded.readings)


def test_late_nul_bytes_that_are_not_utf16_make_a_file_not_one_text(pc):
    assert pc.decode(b"plain text\n" * 1000 + b"\x00\x00\x00\x01\x02\x00\x00\xff") is None


# Mixed encodings, whatever comes first and however short it is: every reading is searched.
def secret_line():
    """An address and a made-up private term (#3 in the names file) on one line."""
    return j("mail dana", "@", "corp-mail", ".co.uk about Quillfeather\n")


def utf16_notes(encoding, bom=b""):
    """UTF-16 text long enough to outweigh a short UTF-8 line, holding term #4."""
    return bom + ("notes after the join\n" * 40 + "met at Marrowby Hall\n").encode(encoding)


MIXED = {
    # (a) a short UTF-8 line, then UTF-16 (both parities of the join)
    "utf8-then-utf16le": lambda: secret_line().encode() + utf16_notes("utf-16-le"),
    "utf8-odd-then-utf16le": lambda: ("x" + secret_line()).encode() + utf16_notes("utf-16-le"),
    "utf8-then-utf16be-bom": lambda: secret_line().encode() + utf16_notes("utf-16-be", b"\xfe\xff"),
    # (b) UTF-16, with or without a mark, then a UTF-8 line appended
    "utf16le-bom-then-utf8": lambda: utf16_notes("utf-16-le", b"\xff\xfe") + secret_line().encode(),
    "utf16le-then-utf8": lambda: utf16_notes("utf-16-le") + secret_line().encode(),
    "utf16be-bom-then-utf8-odd": lambda: utf16_notes("utf-16-be", b"\xfe\xff") + ("y" + secret_line()).encode(),
    "utf32le-bom-then-utf8": lambda: (b"\xff\xfe\x00\x00" + "notes\n".encode("utf-32-le") * 20
                                      + secret_line().encode()),
    # (c) UTF-8, then UTF-16, then UTF-8 again
    "utf8-utf16-utf8": lambda: (b"start\n" + utf16_notes("utf-16-le") + secret_line().encode()),
    "utf8-utf16be-utf8": lambda: (b"odd start\n" + utf16_notes("utf-16-be") + secret_line().encode()),
}


@pytest.mark.parametrize("name", sorted(MIXED))
def test_cli_mixed_encodings_are_refused_and_every_part_is_searched(tmp_path, names_file, name):
    (tmp_path / "log.txt").write_bytes(MIXED[name]())
    result = run([str(tmp_path / "log.txt")], env_names=names_file, tmp=tmp_path)
    assert result.returncode == 1, result.stdout
    assert "log.txt: file mixes encodings or is not text: refused" in result.stdout
    assert "real-looking email address" in result.stdout
    assert "private term (#3 in the names file)" in result.stdout
    if "utf32" not in name:
        assert "private term (#4 in the names file)" in result.stdout
    assert "quillfeather" not in result.stdout.lower() and "marrowby" not in result.stdout.lower()


def test_a_file_in_one_encoding_with_a_secret_in_another_reading_is_refused(tmp_path, names_file):
    # clean as UTF-16 LE, yet its UTF-8 reading would show nothing: the term is found anyway
    (tmp_path / "out.txt").write_bytes(b"\xff\xfe" + ("first\n" + secret_line()).encode("utf-16-le"))
    result = run([str(tmp_path / "out.txt")], env_names=names_file, tmp=tmp_path)
    assert result.returncode == 1
    assert "out.txt:2: real-looking email address" in result.stdout
    assert "out.txt:2: private term (#3 in the names file)" in result.stdout
    assert "mixes encodings" not in result.stdout


@pytest.mark.parametrize("encoding,bom", [
    ("utf-16-le", b"\xff\xfe"), ("utf-16-le", b""), ("utf-16-be", b"\xfe\xff"), ("utf-16-be", b""),
    ("utf-32-le", b""), ("utf-32-be", b""), ("utf-32-le", b"\xff\xfe\x00\x00"),
])
def test_cli_clean_utf16_and_utf32_files_pass(tmp_path, names_file, encoding, bom):
    text = "Plain notes, … a bullet • and café.\r\n" * 30 + "Last line, no newline"
    (tmp_path / "clean.txt").write_bytes(bom + text.encode(encoding))
    result = run([str(tmp_path / "clean.txt")], env_names=names_file, tmp=tmp_path)
    assert result.returncode == 0, result.stdout
    assert "1 file(s) clean" in result.stdout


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
