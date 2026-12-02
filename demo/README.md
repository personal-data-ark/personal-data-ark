# The demo

**Built.** The made-up life and its loader (stage B of the [roadmap](../docs/roadmap.md)), the
sources reading it as they would real accounts (stage C), the parts the walk-through below uses
(stages D to K), and the one-command start and the scripted walk-through (stage L).

## The made-up life (built)

`demo/` generates one invented person's life: 40 contacts (family, friends, colleagues,
neighbours, and eight companies that send notices), about 300 messages over the eight weeks
before a fixed **anchor date**, a calendar running three weeks past it, and 12 errands. The
same **seed** and anchor give the same life, byte for byte; nothing reads the clock, so a
run next week is identical. Both are in the settings file (`demo.seed: 7`,
`demo.anchor: 2026-10-05`, the life's "today"). Names, companies and places are invented;
addresses are on reserved domains; phone numbers are in the fictional 555-01xx range.

```sh
docker compose -f deploy/compose.yaml --profile demo up -d    # generate and load it: the one command
python -m demo generate                                       # or write the files here (demo/life/)
python -m demo load                                           # and load them through the dev override
```

The compose profile runs the generator in a bare Python container with no network, into a
volume, and loads its rows into the demo database `store_demo` with `psql`. It never writes
your own `store`: the settings and the generator refuse a demo database named like yours,
`python -m demo load` takes no database but the settings' demo one, and the SQL itself
refuses any database that is not the demo's by name or lacks the mark the store's first
start puts on the demo database alone.

A store made before that mark existed has a demo database without it, so the load is
refused. Put the mark on the **demo database only**, once, with this one statement (it
changes a comment, nothing else; never run it on your own `store`):

```sh
docker compose -f deploy/compose.yaml exec store psql -U ark -d postgres -c "comment on database store_demo is 'personal-data-ark: the made-up life''s database'"
```

That is with the default names (store user `ark`, demo database `store_demo`); if your
settings name them otherwise, use yours. Do not reach for `down -v` here: it deletes the `store-data` volume, and with it your own
database. (The tests' own project, `ark-test`, is made from nothing with `down -v`; that is
safe because it holds no data of yours.)

The conformance suite's fixture (`conformance/fixture/life.json`, stage H2) goes through the same
loader: `python -m demo generate --fixture conformance/fixture/life.json` (and `load --fixture`)
writes it in the same shape, with the same database checks, in place of the generated life
(`demo/fixture.py`, DR-45).

`--out` is replaced only when it holds a previous run's output and nothing else (its
manifest carries the generator's own schema id and lists every file); any other folder is
refused untouched. What it writes:

| Path | What |
|---|---|
| `mail/INBOX/`, `mail/Sent/` | the mailbox: Maildir folders (`cur`, `new`, `tmp`) of RFC 5322 messages, `!` in place of Maildir's `:` |
| `calendar.ics` | the calendar (RFC 5545, times in UTC, a weekly event's on the life's own zone `Etc/GMT+7` so its weekday holds; weekly events, a moved and a cancelled occurrence, all-day events) |
| `people.json`, `errands.json` | the person and every contact (names, addresses, phones), the errands |
| `store_demo.sql` | the bronze and errands rows for `store_demo` |
| `manifest.json` | seed, anchor, counts, the planted cases, every file's SHA-256 |

**The mailbox and the calendar files are the demo's own path**: the sources (stage C) read
them through a fake IMAP server, over TLS, and the calendar source, as they would read real
accounts, and fill silver and gold of `store_demo` on their schedule
([sources/README.md](../sources/README.md)). `store_demo.sql` is stage B's direct load of the
same bronze rows, kept as a check: the rows read over IMAP equal it column for column. A few awkward cases
are planted on purpose for the later stages' tests and named in the manifest: one friend's
three unanswered messages in the anchor's week, a message holding a phone number and an
address, a stranger's message addressing the assistant with instructions, a sign-in code and
a temporary password, and a subject that must be encoded.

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
memory for the demo's local model (8 GB works slower, or smaller with `assistant.small_gpu`), a Tailscale account for the tunnel and the
page, and a Claude plan that allows custom connectors. On Linux the core runs and
CI's Linux job checks it on every push; the action agent there, and macOS, come later
(the README's Platforms).

## Start it, and the walk-through as a script

`sh scripts/demo.sh` (or `scripts\demo.ps1` on Windows) brings the demo up from a clean clone
(README, Install). `python -m demo.walkthrough` drives S1, S2, S3 and S5 above on the reference
build with a scripted stand-in model, the caller over MCP and your side through the page's own
API, then S6 through the action agent's gate in-process (the VM is not in it), and says what each
showed (DR-85); S4 is a stranger's bring-up from the README. It needs Docker and runs in the tests'
project (`ark-test`).

### With the installer

`python -m ark.install` (or an AI agent following AGENTS.md) installs the same made-up life in a Docker
project of its own, `ark-demo`, then tours it one step at a time: it names the page and what to do there, and leaves every action
on the page to you. A mock AI plays the outside caller on a page of its own beside the Ark's page (`python -m
demo.mockai`, started once in a window of your own; `demo/mockai.py`), over the connector on 127.0.0.1: you send each
step's questions when you are ready and see each answer as the gateway gave it, with what crossed; an agent guiding
you reads only each step's verdicts. At the tour's end it can connect your own AI: Claude Code on this
computer through the gateway's local entry, or a remote AI through Funnel, on made-up data alone, each explained
before it is set up (docs/commands.md).
