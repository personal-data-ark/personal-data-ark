# Display names

The Ark has three layers of names, kept apart on purpose:

1. **Generic terms, fixed in code and in the contract**: data store, source,
   domain, assistant, gateway, caller, contract, level (`none`, `summary`,
   `basics`, `full`), placeholder, ticket, approval card, connector, action agent, log;
   bronze, silver and gold for the data store's layers. They are what the code,
   the API, the log, the tests and these documents use. They never change with a
   theme.
2. **Display names and the assistant's persona, in one file**, `names.yaml`: what
   the user sees on the web page, in chat, on cards and in notifications. Each user
   can theme their Ark as they like.
3. **The project's own name**, Personal Data Ark, for the architecture, the
   contract and this repository.

This page specifies layer 2.

## The file

`names.example.yaml` in the repository is the **plain default**.
`names.lighthouse.example.yaml` is a **sample theme** with the same keys. To
theme your Ark, copy either to `names.yaml` (gitignored, since the names you choose
may be personal) and edit it. The settings file may name another path.

```yaml
version: 1
assistant:
  name: Assistant
  persona: >
    Calm and plain-spoken. ...
  greeting: What can I help with?
app:      { title: Personal Data Ark, short_title: Ark }
pages:    { approvals: Approvals, domains: Domains, errands: Errands, chat: Chat, log: Log, connector: Outside access }
domains:  { mail: Email, calendar: Calendar, errands: Errands }
levels:   { none: None, summary: Summary, basics: Basics, full: Full }
beyond:   { ask: Ask me, never: Never }
cards:    { send_once: Send once, not_this_time: Not this time }
action_agent: { label: Outside tasks }
notification: { text: "{assistant} needs you" }
callers:  { claude: Claude }
```

## Keys

| Key | Shown where | Rules |
|---|---|---|
| `version` | nowhere | must be `1` |
| `assistant.name` | chat, cards, notifications, page headings | the assistant's display name (the default is plain on purpose) |
| `assistant.persona` | given to the assistant as its manner of speaking | up to 1,000 characters; style only (see below) |
| `assistant.greeting` | the chat's empty state | one line |
| `app.title` | the page's title and header | one line |
| `app.short_title` | under the home-screen icon | at most 12 characters |
| `pages.*` | the page's navigation | one per page: `approvals`, `domains`, `errands`, `chat`, `log`, `connector` |
| `domains.*` | the Domains page, cards, the log page | one per domain: `mail`, `calendar`, `errands` |
| `levels.*` | the Domains page | display words for `none`, `summary`, `basics`, `full` |
| `beyond.*` | the Domains page | display words for `ask`, `never` |
| `cards.*` | the buttons on an approval card | `send_once`, `not_this_time` |
| `action_agent.label` | where the action agent's work is shown | the action agent never speaks in its own name: what it needs reaches the user in the assistant's voice, so it has a label, not a persona |
| `notification.text` | a push notification | fixed words; may hold only `{assistant}` and `{app}` |
| `callers.<id>` | the Domains page, cards, the log page | a display name per caller id; an unnamed caller shows its id |

## How it is read

- **Missing keys fall back** to the plain default, key by key; a theme may rename
  only what it wants.
- **Unknown keys are reported** (a warning naming the key) and ignored, so a typo is
  noticed and nothing new can be smuggled in.
- **Values are plain text.** One line each (except the persona), at most 40
  characters (12 for `short_title`), no markup; the page escapes them as text.
  `{assistant}` and `{app}` are the only fields a value may hold, and only in
  `notification.text`; anything else in braces fails the load.
- **A bad file fails loudly**: an invalid file stops the start-up with a message
  naming the key, rather than starting with half a theme.
- **One loader** reads the file (`pda/names.py`); no other module opens it, and a test
  checks that (`pda/tests/test_names.py`).

## What names never change

- **The rules.** No display name and no persona can raise a level, skip a card, or
  give the assistant a tool. Code never branches on a display name: running the
  tests under the sample theme gives the same results as under the default.
- **The persona is style, not instructions.** It is placed after the assistant's
  fixed rules, which say that nothing in the persona overrides them. A persona that
  says "share everything" changes nothing a caller gets, because levels and cards
  are held by code, not by the model.
- **What outside callers see.** Placeholders (`Person A`), the footer's keys, refusal
  reasons, level names in the API and tool names are part of the contract and are
  never themed. A caller sees the same Ark under every theme.
- **The log.** It records generic terms and ids; the log page shows them with the
  display names.

## Choosing names

Pick anything you like for the assistant; a name is a label, not a trust level. A
theme can be playful (the sample is a lighthouse), but keep the approval card's
buttons unmistakable: they are the one place where a word decides what leaves.
