# Roadmap

v0.1 is built in stages, in this order. Each stage is one pull request and leaves
something usable on its own. The folder READMEs and the other documents name the
stage that builds a piece by its letter; this page is where the letters are
defined. Until a stage is merged, what it delivers is a design, not code. The end-to-end
scenarios the tests cite as S1 to S6 are defined in [scenarios.md](scenarios.md).

| Stage | Name | What it delivers |
|---|---|---|
| **A** | The front door | The design: README, architecture, threat model, the contract v0.1, the display names spec, the connector's design, the decision record; the repository's policies and its pre-commit, pre-merge-commit and commit-msg hooks with the privacy check |
| **B** | The data store and the made-up life | The compose file with Postgres in three layers (bronze, silver, gold) plus the durable errands and gateway tables, and a catalog entry for every table; the settings file with example values; the display names loader; the generator of a made-up life (one person, their contacts, mail, calendar and errands), deterministic from a seed and a fixed anchor date, loaded into the demo database by one command |
| **C** | The sources | Real mail (IMAP, read-only: headers only, never a write) and calendars (an ICS file or https address, recurrences and time zones worked out) read into the data store, and the pipeline runner (`python -m sources run`) that turns what a source gave into clean records and the shapes the gateway reads, on a schedule in compose; the demo reads the made-up life through a fake IMAP server on the internal network, and your own accounts through an opt-in override, the sources' one way out |
| **D** | Errands and the web page's shell | The user's own to-do list (add, edit, tick off, due dates), kept in the data store's durable errands table by the page's server, its one writer; the web page's shell (Svelte, phone-friendly, installable to the home screen, display names from the names file, the later pages as placeholders), served to the user's tailnet only by its sidecar (`tailscale serve`), which tells the server who is asking: it admits the one login the settings name |
| **E** | The gateway's core | Callers, contracts, levels per domain, placeholders and the log; the records path (`get_details`), so a local MCP client gets answers held to its levels; the gateway's own container and internal API, and the local stdio entry run inside it (built: [gateway/README.md](../gateway/README.md)) |
| **F** | Tickets, cards and approvals | Tickets, approval cards on the web page, the Domains and Log pages, and the push sender; a detail beyond a level released once, after approval (built: [gateway/README.md](../gateway/README.md), [web/README.md](../web/README.md), [deploy/README.md](../deploy/README.md#notifications)) |
| **G** | The assistant | The local assistant on a local model (Hermes Agent in two profiles on the Ark's own Ollama, the gateway's tools alone): chat with your own data on the web page, "add an errand" by chat as a proposal you add, and the worded path (`ask`) for callers, reading at the caller's levels and checked by the gateway (built: [assistant/README.md](../assistant/README.md), [deploy/README.md](../deploy/README.md#the-assistant)) |
| **H** | The connector | The internet-facing remote MCP server: OAuth sign-in (claude.ai by its client metadata document, no registration, S256, hashed short-lived tokens), the guards and the spike close, the enrolment window and the consent card on the page, the kill switch held in the gateway, the internal port with its shared secret (the local stdio entry came with stage E; built: [connector/README.md](../connector/README.md), DR-40 to DR-44) |
| **H2** | The conformance suite | A test suite that checks any build's connector against every *outside* requirement of the contract, on a made-up fixture life: the fixture, the runner (`python -m conformance`, imports nothing of the implementation) and its report, the reference build's conformance mode (the made-up life alone), and one command against the reference build (built: [conformance/README.md](../conformance/README.md), DR-45 to DR-47) |
| **I** | The connector's deployment | The connector's own container and network, and the tunnel sidecar that gives it a public HTTPS address |
| **J** | The action agent's VM | The virtual machine the action agent runs in, built from a script, its network walled to its own proxy, reached only through the host-side door |
| **K** | The action agent's gate | Every action as an approval card showing exactly what will be done and where; nothing with an outside effect without approval; reports worded by code |
| **L** | Install, CI and the walk-through | Pinned dependencies and a one-command start; CI running the tests, gitleaks and the privacy check on every push and pull request, and checking the containers' networks on Linux; the scripted walk-through of the demo |
| **M** | Launch | The independent security review's findings addressed, release notes, and the repository made public with v0.1 tagged |

What v0.1 leaves for later is listed in the [README](../README.md#not-in-v01) and
in the [contract](contract/CONTRACT.md#14-not-in-v01).
