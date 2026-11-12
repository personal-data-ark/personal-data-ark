# The connector

The internet-facing door: remote MCP over streamable HTTP, OAuth sign-in, guards, the kill switch, and the one internal port to the gateway with its shared secret; also a local stdio MCP entry for the operator's own client, run inside the gateway's container as a named local caller. It stores no personal data; answers pass through it in transit. See [docs/connector.md](../docs/connector.md).

**Status:** not built yet. Built in ([roadmap](../docs/roadmap.md)): stage H (the connector); stage I (its container and tunnel).
The design is in the [README](../README.md) and the [architecture](../docs/architecture.md).
