# The assistant

The local model and agent that answers in words: **Hermes Agent** (pinned to commit
`952c941e741e922a9be8fc403c8944c6e96318bb`, Hermes 0.21.5) on a local model (`qwen3.5:9b` by
default) served by the Ark's own **Ollama** (0.40.16, pinned by digest), with the gateway's read
tools alone. It has no route to the data store, the page or the internet: it reaches the gateway's
two doors and its Ollama, and nothing else (PDA-51, DR-34).

**Status:** stage G built: the chat on the page, "add an errand" by chat, and the worded path
(`ask`) for callers ([roadmap](../docs/roadmap.md)).

## Two profiles

| Profile | Container | Reads as | Tools | Used for |
|---|---|---|---|---|
| `chat` | `assistant` | the caller `assistant` (full everywhere, beyond never: DR-35) | `get_details`, `propose_errand`, `propose_action` (stage K: an action card for the user, DR-65) | the user's chat on the page |
| `ask` | `assistant-ask` | **the caller who asked**, in its session, at its levels (DR-36) | `get_details` | an outside caller's `ask` |

Each is a `config.yaml` and a `SOUL.md` written from the settings and the names file by
`python -m assistant profile` (compose: the one-off `assistant-setup` service, with no network):

- every built-in toolset of Hermes off and the API server's toolset list empty, so the gateway's
  MCP door is its one source of tools (only the tools named above); tool search off; memory and
  the user profile off; approvals manual;
- the model from the Ark's Ollama (`http://ollama:7430/v1`) with the window Ollama serves (the
  settings' `assistant.num_ctx`, 64K at least; its cache type in the config's header, DR-144), and
  no thinking (`agent.reasoning_effort: none`: a turn ending in reasoning alone gives no answer);
- the chat's persona from the names file (`assistant.name`, `assistant.persona`): style alone. The
  rules are the gateway's code: nothing a model says raises a level, answers a card or skips the
  log (PDA-52). The ask profile has no persona: it answers briefly, from the records it is shown.

Every profile (the ask and the chat, the user's stack and the tests' alike) has a Hermes custom-provider
entry for the model's address whose `extra_body`, merged by Hermes into every request to it, sets
`temperature: 0` and a fixed `seed` (DR-60, DR-267). `--fixed-sampling` (the red team's compose still
passes it) changes nothing.

`start.sh` (the containers' start) copies the profile into Hermes's home, writes Hermes's `.env`
from the two secrets the gateway keeps for that profile (its API server's key; the token for the
gateway's door), empties Hermes's session store and links it into the container's own tmpfs
(`/run/hermes-state`), and runs Hermes's API server (port 7420 inside the container) alone (DR-76).

## How the gateway uses it

`client.py` is the gateway's client for the profiles' API servers (OpenAI chat completions,
answered whole). Before each use it checks Hermes lists no built-in toolset as enabled; the
model's reasoning is never taken for an answer. It waits for an answer `deadlines.ANSWER` seconds
in all; a run Hermes is still in after that keeps its profile closed until `idle()` (Hermes's own
count of its live runs) says it is over (DR-36). Each profile bounds a run by its own limits
(`pda/deadlines.py`): eight or ten model calls, each one attempt with a timeout and no automatic
recovery, each tool call a timeout. Hermes keeps nothing beyond the turn (DR-76, DR-94): each request
names a fresh session (`X-Hermes-Session-Id`), which the client has Hermes delete before the turn
returns (within `deadlines.FORGET`, after the answer), then deletes again after it until Hermes answers
404 (15.5 s at most), then sweeps every session left before it (all of Hermes's list, page by page). A
delete that still fails is logged by its kind (`gateway: hermes-delete: refused 409 (the chat profile)`)
and counted on the Domains page (DR-95); a run the gateway stopped waiting for, left for a later sweep, is
counted there too until a sweep removes it (`pending_deletes`, DR-99).

- **Chat** (`gateway/ask.py`, `converse`): the page's turn, today's date and the conversation go to
  the chat profile while the gateway holds the chat's lease; its reads come back through the door
  as the caller `assistant`; any errand it proposes comes back for the page to show (DR-37).
- **Ask**: the caller's question and purpose go to the ask profile as quoted data while the gateway
  holds the ask lease; its reads come back as that caller; the gateway then places placeholders on
  the answer, logs it and sends it (DR-36).

## Run it

See [deploy/README.md, "The assistant"](../deploy/README.md#the-assistant): pull the model once,
then add `deploy/compose.assistant.yaml` to the compose command. A 10-12 GB GPU suits the default
model; on 8 GB, `assistant.small_gpu: true` (deploy/README.md, "A smaller GPU"). The model's door prints
each call's timing on its log, numbers alone (DR-145).

## Tests

```sh
.venv/Scripts/python -m pytest assistant/tests -q -m "not model"    # no GPU: the stand-in model
.venv/Scripts/python -m pytest assistant/tests -q -m model          # the real model, on the GPU
```

`standin.py` is a stand-in for the model server: a small OpenAI-compatible server that answers in
Ollama's place with scripted tool calls and answers (an errand to add becomes `propose_errand`
with its date; "fill in the test form with name: value; ..." becomes `propose_action`; mail, calendar and errand words a `get_details` call; tool results an answer from
the records' lines), keeping every request for the tests to read. `test_compose_assistant.py`
brings up the real chain (Hermes in both profiles, the gateway's doors, the page) with the
stand-in, or with the real model under `-m model`: the assistant answers a made-up question from
the store by chat; S3's chat path ("pick up dry cleaning, Friday" lands as an errand once the user
adds it); a local MCP client's `ask` through the stdio entry gets a worded answer with
placeholders, and no made-up person's name crosses at summary or basics; the tools offered to the
model are the gateway's two alone; each profile's container reaches its own door and its model
alone (not this machine, the other door or the other profile's API server); and Hermes counts a run
as live until it is over (the stand-in makes a model call slow on purpose), which the gateway waits
on after it gave up on a run.
`test_profile.py`, `test_client.py` and `test_standin.py` need no Docker.

## The model's door

`model_door.py` (the `model-door` service, DR-78) stands in front of the Ark's one Ollama, on `model` as
`ollama:7430`: it passes the profiles' model calls (chat, generate, the model list and details) and
refuses Ollama's admin API (create, copy, delete, pull, push) and anything else without passing it on.
