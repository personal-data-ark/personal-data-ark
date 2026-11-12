# Decision record

Choices made while building this repository that a reader might otherwise wonder
about. Numbered `DR-n`; a later decision that changes one says so and the old one
stays, marked. Requirements of the contract are numbered `PDA-n` in
[the contract](contract/CONTRACT.md), not here.

## DR-1: The repository's layout

```
README.md  LICENSE  NOTICE  SECURITY.md  CONTRIBUTING.md  CODE_OF_CONDUCT.md  CHANGELOG.md
names.example.yaml              display names and persona: the plain default
names.lighthouse.example.yaml   the same keys: a sample theme
requirements-dev.txt            pinned test dependencies for the repository's own tooling
.githooks/                      pre-commit, pre-merge-commit and commit-msg hooks (core.hooksPath)
scripts/                        repository tooling: privacy_check.py
docs/                           architecture, threat model, connector, names spec, this record
docs/contract/                  the Personal Data Ark contract and its own changelog
conformance/                    the contract's test suite and fixture life; imports nothing below
store/                          schemas (bronze / silver / gold), catalog, pipeline runner
sources/                        mail_imap/, calendar_ics/, errands/
gateway/                        callers, contracts, levels, placeholders, tickets, cards, log, MCP tools
connector/                      remote MCP, OAuth, guards; local stdio MCP
assistant/                      Hermes Agent profile, chat API
action_agent/                   VM build, gate
web/                            the web page
demo/                           made-up life generator, walk-through
deploy/                         compose file, sidecars, push sender, settings example, platform notes
tests/                          the repository's own tooling tests and cross-part tests
```

Refinements to the first sketch of the layout:

- **`scripts/` and `.githooks/`** hold the repository's tooling, apart from the parts.
- **Tests sit with their part** (`gateway/tests/`, `connector/tests/` and so on), so
  a part can be read and run on its own. The top-level `tests/` holds the tooling's
  tests (the hooks, the privacy check) and tests that cross parts.
- **The contract has its own folder**, `docs/contract/`, with its own version and
  changelog, so it can be read, cited and versioned apart from the code.
- **Display names**: `names.example.yaml` (the plain default) and
  `names.lighthouse.example.yaml` (the sample theme) are committed; the user's own
  `names.yaml` is gitignored, since a user's chosen names may be personal.
- Each part's folder holds a short README until its part is built, so the layout
  can be read before the code exists. Sub-folders (such as `sources/mail_imap/`)
  are made by the part that fills them.

## DR-2: Licences

Code under the Apache License 2.0. Documentation and diagrams under CC BY 4.0, so
they can be quoted and adapted with credit; code samples inside the docs may also
be used under Apache 2.0, so they can be pasted into code. NOTICE says so. The code
of conduct adopts the Contributor Covenant 2.1 by reference and link.

## DR-3: The privacy check is corpus-free

`scripts/privacy_check.py` looks for personal data by shape (addresses, phone
numbers, public IP addresses, user folders, key shapes) and holds no list of real
people. What is particular to one maintainer's machine lives in a file outside the
repository, named by `PDA_PRIVATE_NAMES`; the check never prints its path or its
terms, and withholds any match or file path that contains one. A line may keep a
pattern on purpose with `privacy-check: allow`; that marker never excuses a private
term. Standard library only, one script, three modes (staged, tracked, given paths)
plus a commit-message mode. It complements gitleaks, which knows far more secret
formats.

## DR-4: The hooks fail closed, and the message is checked too (amended by DR-7)

A missing gitleaks or Python refuses the commit instead of skipping the check:
a check that silently does not run is worse than none, because it is trusted.
A commit-msg hook runs the privacy check on the message too (every check but email
addresses, which commit trailers carry), since a message is as permanent as a
file. Both are installed with `git config core.hooksPath .githooks`.

## DR-5: The caller's tools are fixed by the contract

The contract names the three MCP tools every Personal Data Ark offers a caller,
`ask`, `get_details` and `get_answer`, and the footer every answer ends with
(status, contract, level, ticket, time). Fixing them is what lets one conformance
suite test any build from outside. A build may offer more tools only if the
contract allows them (v0.1 allows none).

## DR-6: How the conformance suite answers approval cards (open, for the suite's part)

Some outside-visible requirements need a card answered (a ticket released once,
a denied ticket). A caller can never answer a card, by design, so the suite needs
the operator's side. Proposed: a build under test offers a conformance mode with a
test-only way to approve or deny a card by its ticket, off by default and refused
outside that mode. The suite's part settles the details and records them here.

## DR-7: The hooks see merges, every line of a message, and terms inside identifiers

Amends DR-4 after review. The commit-msg hook checks **every line** of a message,
git's comment lines included, since `-m`, `--cleanup=verbatim` or another
`core.commentChar` commits them; email addresses are allowed only on trailer lines
(`Co-Authored-By: Name <address>`), not across the whole message. A
`pre-merge-commit` hook runs the pre-commit checks on a merge. Private terms match at
subword boundaries (`term_pg`, `TermClient`, a two-word term split by `_` or a line
break), never inside a longer lowercase word. UTF-16 and UTF-32 files are read as
text. A maintainer's clone can require the names file (`git config pda.requireNames
true`), while strangers and CI keep the patterns-alone default. What the hooks
cannot see (cherry-pick, rebase, a pull request merged on GitHub) is left to CI,
which will run the same checks; until it exists, the person who merges runs them.
The hook tests fail, rather than skip, when gitleaks is missing.
