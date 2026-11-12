# Contributing

Thank you for helping. Personal Data Ark is a reference implementation of the
[Personal Data Ark contract](docs/contract/CONTRACT.md): changes should keep it
readable, small and true to the [threat model](docs/threat-model.md). By taking
part you agree to the [code of conduct](CODE_OF_CONDUCT.md).

## Set up

You need git, Python 3.9 or newer, and [gitleaks](https://github.com/gitleaks/gitleaks) 8.x
(`winget install Gitleaks.Gitleaks` on Windows, `brew install gitleaks` on macOS,
or a release binary). Then, in your clone:

```sh
git config core.hooksPath .githooks          # turn the hooks on (once per clone)
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt   # .venv/bin/python on Linux and macOS
.venv/Scripts/python -m pytest tests -q
```

`core.hooksPath` makes git run `.githooks/pre-commit`, `.githooks/pre-merge-commit`
and `.githooks/commit-msg` from the repository itself. Open a new shell after
installing gitleaks, so the hook can find it.

## The hooks, and why a commit can be refused

Every commit goes through:

1. **gitleaks** on the staged changes (`gitleaks git --pre-commit --staged --redact`);
2. **the privacy check** on the staged files (`python scripts/privacy_check.py --staged`),
   reading the staged content, not the working copy;
3. **the privacy check** on the commit message (`--message`): every line, git's
   `#` comment lines included (with `-m`, `--cleanup=verbatim` or another
   `core.commentChar` they are committed). Email addresses are allowed in a message
   only on trailer lines, `Some-Token: Name <address>` (`Co-Authored-By:`,
   `Signed-off-by:`); anywhere else they are checked as in a file. `git commit -v`
   puts the diff in the message file, removed lines too, so commit without `-v` when
   a commit removes a line the check refuses.

A merge that makes a commit goes through the same: `.githooks/pre-merge-commit` runs
the pre-commit hook's checks on the staged merge result, and git runs the commit-msg
hook on the merge's message. If gitleaks or Python is missing, the commit is
**refused**, with a line saying how to install it: the hooks fail closed. Never
commit with `--no-verify`.

**What the hooks do not see.** `git cherry-pick` and `git rebase` run neither hook,
and a pull request merged on GitHub (a squash's message, its title and body) never
passes through anyone's hooks. CI will run the same checks over every push and pull
request; it is not set up yet (it comes with the install-and-CI stage of the
[roadmap](docs/roadmap.md)). Until then, whoever merges a pull request runs the check
on what the hooks did not see: `python scripts/privacy_check.py --tracked` on the
result, and `--message FILE` on a file holding the pull request's title and body (and
the squash message, if it differs).

The privacy check looks for personal data **by shape**, without any list of real
people:

| It refuses | Use instead |
|---|---|
| a real-looking email address, including any GitHub no-reply address and an address on a country domain that is also a file suffix (`.md`, `.sh`, `.py`) | `ada@example.com`, `@example.org`, `@example.net`, or a `.example`, `.invalid`, `.test` or `.localhost` domain |
| a phone number outside the fictional ranges | North American `555-0100` to `555-0199` (`(415) 555-0142`); UK drama numbers, `+44 20 7946 0000` to `+44 20 7946 0999` |
| a public IP address | private ranges, `127.0.0.1`, `100.64.0.0/10`, and the documentation ranges `192.0.2.0/24`, `198.51.100.0/24`, `203.0.113.0/24`, `2001:db8::/32` |
| a user folder naming a person (`C:\Users\...`, `/home/...`, `/Users/...`, in any case) | `C:\Users\<name>`, `/home/you`, `%USERPROFILE%`, `$HOME` |
| a key or token by its shape (a private key block, cloud and API keys, JWTs) | a placeholder such as `<your-key>`, or build test values at run time |
| a staged `.claude/settings.local*` file, at any depth and in any case (`.claude/settings.local.json`, a `.bak` copy of it) | nothing: that file holds one machine's settings and is never committed |

Files are read as UTF-8, or as UTF-16 or UTF-32 when a byte-order mark or the
pattern of NUL bytes says so (Windows PowerShell 5.1's `>` writes UTF-16). A file
still judged binary is named in the output (`path: binary file, not checked`) and
not refused.

**The allow marker.** A line that must keep a pattern on purpose (a public DNS
resolver in a network test, say) can end with a comment holding
`privacy-check: allow`, with a reason. Reviewers read every marker. The marker never
excuses a private term or the local settings file.

**Tests that need a planted value** build it at run time from pieces
(`"dana" + "@" + "mail" + ".com"`), so no real-looking value sits in a committed
file. See `tests/conftest.py`. The hook tests need gitleaks and fail, saying so,
when it is not on PATH; set `PDA_SKIP_GITLEAKS_TESTS=1` to skip them knowingly.

### The private names file (maintainers)

The check reads one more list if the environment variable `PDA_PRIVATE_NAMES` names
a file: plain text, one term per line, `#` comments and blank lines ignored. Keep it
**outside the repository**: it is where a maintainer lists what must never appear
here (their own names, the names of their own systems).

A term matches ignoring case, at subword boundaries: at the start or end of the
text, next to any character that is not a letter or digit (`_` and `-` included),
between a letter and a digit, and at camelCase transitions. So a term `Brindle` is
found in `brindle_pg`, `BrindleClient`, `myBrindle` and `BRINDLE_HOST`, but never
inside a longer lowercase word (`brindled`). The words of a two-word term `Otter
Cove` may be joined by any run of non-alphanumerics, a line break included
(`Otter-Cove`, `otter_cove`, `Otter` at the end of one line and `Cove` on the next),
or by a camelCase transition with nothing between (`OtterCove`).

The check says that it read the file and how many terms; it never prints a term,
only `path:line: private term (#n in the names file)`, where `path:line` is where
the match starts and `n` is the line of the names file. If a line is refused for a
private term, reword it. If the variable is unset, the output says the patterns
alone ran; that is the default, for anyone without a names file and for CI.

**The maintainer's setting.** A maintainer who keeps a names file sets, once per
clone:

```sh
git config pda.requireNames true
```

Then the check refuses to run (exit 2, saying why) when `PDA_PRIVATE_NAMES` is not
set, so a shell opened without the variable cannot commit on the patterns alone.

Run the check yourself:

```sh
python scripts/privacy_check.py --staged          # what the hook runs
python scripts/privacy_check.py --tracked         # every tracked file (what CI will run)
python scripts/privacy_check.py docs README.md    # given files or folders
python scripts/privacy_check.py --message FILE    # a commit message, or a pull request's text
```

### Known limits of the check

The check is a net, not a proof. Reviewers still read every change. It does not
catch:

- **phone numbers written without separators** (`4155550123`): ten bare digits look
  like any other number, so they are not judged;
- **national-format numbers outside North America** (a number written without its
  `+` country code, such as a UK number starting `0`): only North American numbers
  and numbers written with a `+` are judged;
- **a changed check**: the hooks run the working tree's own `scripts/privacy_check.py`
  and gitleaks with the working tree's own configuration (a `.gitleaks.toml`, if one is
  added), so a change to either in the working copy changes what the hook runs.
  Review a change to the check or its configuration as you would a change to the hooks.

## Rules for content

- **Made-up data only**, everywhere: code, tests, fixtures, the demo, docs,
  screenshots and issues. Invented people and places, addresses on the domains
  above, phone numbers in the fictional ranges.
- **Generic terms** in code, logs, the API and docs: data store, source, domain,
  assistant, gateway, caller, contract, level (summary / basics / full),
  placeholder, ticket, approval card, connector, action agent, log; bronze, silver
  and gold for the data store's layers. What the user sees on screen is renamed in
  one file (`names.yaml`, see [docs/names.md](docs/names.md)); code never depends
  on a display name.
- **No absolute paths of your machine**, no host names, ports or accounts of your
  own deployment. Defaults live in the settings file, with example values.

## Changes

- One topic per pull request, with tests. Run `pytest` before you push.
- Add a line to [CHANGELOG.md](CHANGELOG.md) under **Unreleased**.
- A change to the contract's meaning is a new contract version: edit
  [docs/contract/CONTRACT.md](docs/contract/CONTRACT.md), bump its version, add an
  entry to [docs/contract/CHANGELOG.md](docs/contract/CHANGELOG.md), and keep the
  requirement numbers (`PDA-n`) stable: a withdrawn requirement keeps its number,
  marked withdrawn.
- A change that touches the connector, the gateway or the action agent's gate says
  in the pull request which threats in the threat model it affects.
- Larger design choices go in [docs/decisions.md](docs/decisions.md).

## Licensing of contributions

Code you contribute is under the [Apache License 2.0](LICENSE) (its section 5:
contributions are under the same terms). Documentation and diagrams you contribute
are under CC BY 4.0, as [NOTICE](NOTICE) says.
