# Changelog

All notable changes to this repository are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/) once v0.1 is tagged.

The **Personal Data Ark contract** is versioned apart from the code: its own
changes are in [docs/contract/CHANGELOG.md](docs/contract/CHANGELOG.md). An entry
here names the contract version a code release implements.

## [Unreleased]

### Added

- The front door: README, the architecture picture, the threat model, the
  Personal Data Ark contract v0.1, the names file and its spec, the connector's
  design, a roadmap of the build stages (`docs/roadmap.md`), and a decision
  record (`docs/decisions.md`).
- The repository's skeleton: one folder per part, each with a page saying what
  it will hold and which part builds it.
- A pre-commit hook (`.githooks/pre-commit`) running gitleaks and the
  corpus-free privacy check (`scripts/privacy_check.py`), failing closed when
  either tool is missing, and a commit-msg hook running the check on the
  message (every line; email addresses only on trailer lines), and a
  pre-merge-commit hook giving merges the pre-commit checks. Private terms match
  at subword boundaries; UTF-16 and UTF-32 files are read as text; a maintainer
  can require the names file (`pda.requireNames`). Tests prove each refusal in a
  throwaway repository, and fail when gitleaks is missing.
- LICENSE (Apache 2.0 for code), NOTICE (CC BY 4.0 for docs and diagrams),
  SECURITY.md, CONTRIBUTING.md, CODE_OF_CONDUCT.md.

Implements contract: v0.1 (documents only; no code implements it yet).
