# The sources

One folder per source, each reading into the data store's bronze layer and never writing back to where it reads: `mail_imap/` (a mailbox over IMAP, read-only), `calendar_ics/` (an ICS file or address), `errands/` (the local to-do list, the one domain the Ark owns). The demo's sources are files and a fake IMAP server on the internal network.

**Status:** not built yet. Built in ([roadmap](../docs/roadmap.md)): stage C (mail and calendar); stage D (errands).
The design is in the [README](../README.md) and the [architecture](../docs/architecture.md).
