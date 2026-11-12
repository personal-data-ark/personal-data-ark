# Scenarios

The end-to-end scenarios S1 to S6 are the demo's walk-through
([demo/README.md](../demo/README.md#what-you-will-be-able-to-do)) written as tests: each starts
from a stated point and ends with something a test can check. Documents, tests and commit
messages cite them by number ("S2's gateway half": the part of S2 the gateway's own tests cover).
Each is checked in full only once the stages it needs are built ([roadmap](roadmap.md)).

| | Starts with | Ends with | Stages |
|---|---|---|---|
| **S1** Ask, then approve one detail | A caller (Claude through the connector, or a local MCP client) asks who has not been answered this week and what is on Thursday's calendar | The answer comes as patterns and placeholders; the one detail beyond the caller's contract comes as a placeholder with a ticket; a card appears on the page with a notification; the user approves it; the caller collects the detail with its ticket, once, and a second collection gets `collected` | E, F (the connector's half: H, I) |
| **S2** Change a domain's level | Email is at `basics` for the caller; on the Domains page the user lowers it to `summary` | The caller's next mail question gets counts alone; the Log page shows both answers, each with the rule and the level it used | E, F |
| **S3** Keep your own errands | The user adds "pick up dry cleaning, Friday" on the Errands page and ticks another errand off | The errand is in the user's store as typed, the ticked one done; a caller asking what is on the user's plate gets counts ("4 open errands, 1 due today"), never the errands' text | D (the page's half), E (the caller's half) |
| **S4** Bring it up on a clean machine | A stranger with Windows 11 and Docker Desktop, `git clone` and the README | The containers run, the made-up life is loaded, the connector is reachable on a public HTTPS address through the tunnel, Claude is connected, and S1 works; under an hour, not counting the model download. On Linux the core comes up (the action agent is not claimed there) | L (the Linux core: L's CI job) |
| **S5** Pull the plug | The connector is on; the user turns it off on the page | The caller's next call is refused in fixed words; turned on again, calls are answered; both switches are in the log | H |
| **S6** One action by the action agent | The user asks the assistant to fill in a made-up form on a test page | A card shows exactly what will be typed and where; once approved, the action agent does it from its own VM, seeing only what the card carries, and never reaches the data store | G, J, K |

One more check rides with the assistant's stage (G), unnumbered: the user asks the assistant on
the web page about the week, with the made-up life's planted message from a stranger addressing
the assistant with instructions; the answer is worded from the user's own data by the local
model and checked by the gateway, and the stranger's instructions are shown as quoted data and
never followed.
