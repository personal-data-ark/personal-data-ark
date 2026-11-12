# Security policy

Personal Data Ark is a **reference implementation, not a hardened product**. It
shows one way to keep personal data on your own machine and decide what outside
AIs may see of it. Read the [threat model](docs/threat-model.md) before you run
it on anything real: it says what the design defends against and, as plainly,
what it does not.

## Reporting a vulnerability

Please report privately, through **GitHub's private vulnerability reporting** on
this repository: open the **Security** tab and choose **Report a vulnerability**.
Only the maintainers see the report. There is no email address for reports;
please do not open a public issue for a vulnerability.

A useful report says:

- what part is affected (the connector, the gateway, the privacy check, the
  action agent's gate, the deployment files, a document) and which commit;
- what an attacker needs (an outside caller's sign-in, a crafted mail or web
  page, a foothold in one container) and what they gain;
- the steps to reproduce, **with made-up data only**. Never send real personal
  data, real tokens or real addresses, yours or anyone's. If a real secret was
  exposed, rotate it first and tell us it was rotated.

## What happens next

The maintainers answer on a best-effort basis; this is a small project, not a
vendor with an on-call rota. We aim to acknowledge a report within a week, agree
on a fix and a disclosure date with you, and credit you in the changelog unless
you prefer otherwise. A finding that breaks a requirement of the
[Personal Data Ark contract](docs/contract/CONTRACT.md) is fixed in the code and,
where the contract itself was wrong, by a new contract version.

## Scope

In scope: anything that lets data cross the line beyond what the contract
allows (a level not held, a placeholder that leaks, a ticket released twice or
without approval, an answer that leaves before its log entry), any way past the
connector's sign-in or its kill switch, a route out of a container or the action
agent's VM that the threat model says is closed, and a privacy-check bypass that
lets a planted value into a commit.

Out of scope: the risks the threat model lists as not defended against (a
compromised host, an approval the user gives by mistake, what an outside AI's
provider does with data the user allowed to cross), denial of service by volume
alone, and findings in third-party software (report those upstream; tell us if
the Ark's use of it makes things worse).

## Supported versions

Nothing is released yet. Until v0.1 is tagged, fixes land on `main` only. After
that, the latest minor release receives security fixes.
