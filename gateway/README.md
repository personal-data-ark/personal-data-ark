# The gateway

Where the rules are held, in code: callers, contracts, levels per caller and domain, placeholders, tickets, approval cards and the log, and the MCP tools a caller sees (`ask`, `get_details`, `get_answer`). Every answer to a caller passes through here and is logged before it leaves. See the [contract](../docs/contract/CONTRACT.md).

**Status:** not built yet. Built in ([roadmap](../docs/roadmap.md)): stage E (core and levels); stage F (tickets, cards, approvals); stage G (the `ask` path).
The design is in the [README](../README.md) and the [architecture](../docs/architecture.md).
