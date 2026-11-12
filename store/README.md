# The data store

Postgres schemas in three layers (bronze: what a source gave, as given; silver: cleaned records; gold: the shapes the gateway reads, such as a sender's counts per week or a day's events), the durable tables the user owns (errands, the gateway's own tables), a catalog entry for every table and view, and the pipeline runner.

**Status:** not built yet. Built in ([roadmap](../docs/roadmap.md)): stage B (schemas, catalog, the made-up life's loader); stage C (the pipeline runner).
The design is in the [README](../README.md) and the [architecture](../docs/architecture.md).
