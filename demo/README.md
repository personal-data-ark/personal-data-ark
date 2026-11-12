# The demo

**Not built yet.** The demo arrives with the later stages of v0.1; this page says
what it will be, so the README has something true to link to.

The demo is the Ark running on a **made-up life**: one invented person with about
forty invented contacts, a few hundred invented mail messages over eight weeks, a
calendar and a dozen errands, generated from a seed so every run gives the same
data. Nothing in it is real, and the demo never touches anyone's real accounts.

## What you will be able to do

1. **Ask from Claude.** Connect Claude (on the web or the phone) to your demo's
   connector and ask: *"Who have I not replied to this week, and what's on my
   calendar Thursday?"* Claude answers with patterns and placeholders ("Person A
   wrote 3 times, no reply"). One detail beyond what the contract allows comes
   back as a placeholder with a ticket.
2. **Approve on your phone.** An approval card appears on the web page, with a
   notification. You approve it; Claude collects the detail with its ticket, once,
   and finishes the answer.
3. **Set access per domain.** On the Domains page, see what Claude may see of
   Email, Calendar and Errands (summary, basics or full) and lower Email to
   summary. Claude's next mail question gets counts only; the log shows both
   answers and the rule each used.
4. **Keep your own errands.** Add "pick up dry cleaning, Friday" on the Errands
   page, tick one off. Claude, asking what's on your plate, gets "4 open errands, 1
   due today" and not their text.
5. **Pull the plug.** Turn the connector off on the web page: Claude's next call is
   refused in fixed words. Turn it on again; both moments are in the log.
6. **Let the action agent do one thing.** Ask the assistant to fill in a made-up
   form on a test page: a card shows exactly what will be typed and where; you
   approve; the action agent does it from its own VM, seeing only what the card
   carries, and never reaches the data store.

## What you will need

Windows 11 with Docker Desktop (the tested platform), a GPU with 10-12 GB of
memory for the demo's local model, a Tailscale account for the tunnel and the
page, and a Claude plan that allows custom connectors. The core is meant to run on
Linux too, and CI will check it there (planned, stage L of the
[roadmap](../docs/roadmap.md)); the action agent there, and macOS, come later.

The walk-through, the generator (`demo/`) and the one-command start are built in
stages B to L of the [roadmap](../docs/roadmap.md).
