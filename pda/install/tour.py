"""The tour's manifest (docs/designs/install.md, sections 4.00 and 8.2; Part 4.1, DR-200 to DR-208).

Every word the orientation and the tour say lives here, as data, and nowhere else: the orientation (what an Ark
is, before anything runs), the story the tour follows, its steps, Funnel's reminders, and the few fixed sentences
the tour adds around a step (what a step needs, what stands in for the mock AI). A wording change is an edit of
this file alone; `pda/install/tour_run.py` walks the steps and keeps `build/install/tour.json`, and holds no
sentence of its own.

Each step's `explain` says what the documents it lists say, and nothing they do not; the guide shows it, and for
anything more runs `explain` on one of the step's topics. pda/install/tests/test_tour.py holds every step to the
code (INS-15), to the user's side of the page (INS-16) and to the story (INS-36); test_orientation.py holds the
orientation (INS-35). No text here may hold an instruction to an agent (INS-12): no markup but `code`, no
command line outside a code span.

The mock AI's steps (`sign-in`, `levels`, `ticket`, `plate`, `ask`, `switch`) are played on the mock AI's page,
`python -m demo.mockai` (demo/mockai.py, DR-330 to DR-332), and their verdicts read with `python -m demo.narrate
--last --json --step STEP`: `NARRATE_STEPS` below is the design's list of its steps, and test_tour.py holds
demo.narrate's own list equal to it and parses each command with its parser.
"""

from __future__ import annotations

from dataclasses import dataclass

from pda.install.docs import Passage

# --- the orientation (section 4.00) ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Picture:
    """A picture beside a part's words (DR-271): its text, for a terminal or a chat, shown in a fixed-width block as
    it is; the drawn image's path in the clone, for a guide that can show one; and one sentence saying the same.
    `image_png`: the same image as a PNG beside it (scripts/render_images.py), the form a chat shows most often:
    many show no SVG (DR-370)."""
    text: str
    image: str
    alt: str

    @property
    def image_png(self) -> str:
        return self.image.rsplit(".", 1)[0] + ".png"


@dataclass(frozen=True)
class Part:
    id: str
    title: str
    text: str
    docs: tuple[str, ...] = ()
    picture: Picture | None = None


@dataclass(frozen=True)
class More:
    id: str
    title: str
    passages: tuple[Passage, ...]


@dataclass(frozen=True)
class Orientation:
    parts: tuple[Part, ...]
    ask: str
    more: tuple[More, ...]
    done_id: str = "orientation.done"


_INSTALL = "docs/designs/install.md"

# The Three Principles: README.md's "The Three Principles" in short words (the user's, 2026-11-23;
# DR-306), said once here, by the orientation and by `welcome` alike (DR-206).
THREE_RULES = ("Your real data leaves only as your rules allow, or on a card you approve. Outside AIs see "
               "placeholders, not people's names. What comes in from outside is treated as data, never as instructions.")

# The user's wording (2026-11-20, from the install mockup's comments): privacy up front in "What an Ark is",
# building, connecting and hosting your own in "Why", and "any other personal data" for what an Ark holds;
# and (the user, later that day) "Your data stays on your own computer; only the answers you allow are sent,
# to the assistants you choose" in place of "nothing is uploaded or kept anywhere else", which answers do.
# The intro picture (the user's pick, 2026-11-20: "Put the intro picture in the installer and readme"): online
# services, the Ark on your computer, only the answers you allow out to your assistants. The drawn image is the
# README's too; the text is the board's own terminal version, word for word. The words never change apart from it.
# Amended by the user, 2026-11-23 (DR-306): the sources are email and calendar alone, and ChatGPT is marked untested.
# Amended by the user, 2026-12-08: the picture shows what an Ark can hold (more services, your local data, other
# AIs), and its sentence says it is not what is built today. ChatGPT stays marked untested.
INTRO_PICTURE = Picture(
    text="\n".join((
        "Your online services     Your computer            Your AI assistants",
        "+----------------+      +------------------+      +----------------+",
        "| email          | ---> |     Your Ark     | ---> | Claude         |",
        "| calendar       | ---> | your data; you   | ---> | ChatGPT        |",
        "| contacts       |      | decide who sees  |      |   (untested)   |",
        "| shopping       | ---> | what             | ---> | other local AIs|",
        "| smart home     |      |                  | ---> | others         |",
        "| health, fitness|      | your local data: |      |                |",
        "|                |      | apps, files      |      |                |",
        "+----------------+      +------------------+      +----------------+",
        "                                       only the answers you allow",
    )),
    image="docs/images/ark-intro.svg",
    alt=(
        "Your online services, such as email, calendar, contacts, shopping, smart home, and health and fitness, and the"
        " local data on your computer, such as apps you build, files and photos, come into your Ark on your own compute"
        "r, and from your Ark, past your rules, only the answers you allow go out to the AI assistants you choose, such"
        " as Claude, ChatGPT (untested) and other local AIs, in a picture of what an Ark can hold, not of what is built"
        " today."
    ),
)

# The orientation's other pictures (DR-380): drawn like the intro's (docs/images/), each with its text for a terminal
# or a chat and one sentence saying the same. The levels' examples are README.md's own ("Levels").
LEVELS_PICTURE = Picture(
    text="\n".join((
        "What one assistant sees of your email, at each level:",
        "  summary   41 messages; 3 wait on a reply",
        "  basics    Person A, Tuesday, no reply yet",
        "  full      the thread itself, with real names",
        "Beyond its level: ask me (a card on your phone), or never.",
    )),
    image="docs/images/levels-ladder.svg",
    alt="Three levels of what one assistant sees of your email: at summary, counts such as 41 messages and 3 waiting "
        "on a reply; at basics, one line per record with people as placeholders; at full, the thread itself, with real "
        "names, and beyond its level the Ark asks you or never gives.",
)
PLACEHOLDERS_PICTURE = Picture(
    text="\n".join((
        "In your Ark          What an outside AI gets     On your phone",
        "a real name    -->   Person A              -->   Claude asks for a phone",
        "555-0142             [phone of Person A]         [Send once] [Not now]",
        "                     ticket t-7Q2...",
    )),
    image="docs/images/placeholders-tickets.svg",
    alt="A record in your Ark holds a real name and a phone number, an outside AI gets Person A and a placeholder for "
        "the phone with a ticket, and if it asks with the ticket a card on your phone asks you before the detail is "
        "sent once.",
)
SWITCH_PICTURE = Picture(
    text="\n".join((
        "Claude, other AIs  -->  [ Outside access: On ]  -->  Your Ark",
        "                                                     its own assistant (Chat):",
        "                                                     not behind the switch",
    )),
    image="docs/images/outside-switch.svg",
    alt="Outside AIs reach your Ark through one switch on the Domains page, outside access, which refuses and logs "
        "every outside request while it is off, and the Ark's own assistant on your computer is not behind it.",
)
OWN_ASSISTANT_PICTURE = Picture(
    text="\n".join((
        "On your computer                   Elsewhere",
        "The Ark's own assistant (Chat)     Outside AIs (Claude, others)",
        "a local model: nothing leaves      through the connector, at your level",
        "sees everything by default         placeholders, tickets, the switch",
    )),
    image="docs/images/own-assistant.svg",
    alt="On your computer the Ark's own assistant answers in Chat with a local model and nothing leaves, while outside "
        "AIs such as Claude sign in through the connector and get answers at the level you set, with placeholders and "
        "tickets.",
)

ORIENTATION = Orientation(
    parts=(
        Part("what", "What an Ark is",
             "A private home for your personal data. The Ark keeps your mail, calendar and any other personal data "
             "secured and local. Your data stays on your own computer; only the answers you allow are sent, to the "
             "assistants you choose. The AI assistants "
             "you use can ask it questions, and it hands out only what you've agreed to in advance (the level you "
             "set for each assistant) or what you approve at the moment, on your phone. You can see everything they "
             "ever asked.",
             ("README.md",), INTRO_PICTURE),
        # The principle, in the user's words (docs/designs/gold-first.md section 2; DR-268): gold first makes it true.
        Part("numbers", "Consistent and accurate, not approximate",
             "Numbers are worked out by code over all of your records, never counted by the AI from a sample. Ask the "
             "same question twice over the same records and you get the same numbers. The AI words the answer; it "
             "can't change what the records say, and a number it adds that the records don't hold is marked.",
             ("README.md#consistent-and-accurate-not-approximate",)),
        # The user's words, 2026-11-23 (DR-306).
        Part("why", "Why someone would want one",
             "AI assistants are most useful when they know the details of your life, and today that usually means "
             "handing all your data over so the AI can infer the answer you need. With an Ark you own your data and "
             "what your AI assistants get: you connect it to your own data services (your mail and calendar "
             "accounts) and host it yourself, on your own computer, so your data stays private and in your hands. "
             "The Ark then answers from there, at the level you choose for each assistant, and asks you before "
             "anything unapproved can leave.",
             ("README.md#levels",), LEVELS_PICTURE),
        Part("rules", "The Three Principles", THREE_RULES,
             ("README.md#the-three-principles",), PLACEHOLDERS_PICTURE),
        Part("today", "What today is",
             "This installs a demo of the Ark, filled with a made-up person's mail, calendar and errands, so you can "
             "see how it works without connecting anything of yours. It takes about 20 minutes, and the tour shows "
             "you one request from an outside AI, handled safely, start to finish.",
             ("demo/README.md#the-made-up-life-built",)),
    ),
    ask="Ready to start, or would you like to hear more first?",
    more=(
        More("built", "How the Ark is built: the store, the gateway, the page, the connector",
             (Passage("docs/architecture.md", "The components", "opening"),)),
        More("levels", "What an AI sees at each level",
             (Passage("README.md", "Levels"),)),
        More("touch", "What the demo will and won't touch on this computer",
             (Passage(_INSTALL, "9.1 The hard lines", "item:1"),)),
        More("own-data", "What bringing your own data will mean when it is supported",
             (Passage(_INSTALL, "15. Out of scope", "lead:Bringing your own data"),)),
    ),
)

# --- the tour's steps (section 8.2) ----------------------------------------------------------------------------

TOUR_VERSION = 1           # rises when a step is added, renamed or removed; a step says the version that added it
EXPLAIN_MOST = 900         # characters of a step's explanation (section 8.2)

# The request the tour follows (the story, amended 2026-11-20): demo/walkthrough.py's S1_QUESTION, word for word.
STORY_QUESTION = "Who have I not replied to this week, and what's on my calendar Thursday?"

# The steps' needs, by name: an answer the user gave, said in words when a step is passed over.
NEEDS = {
    "demo.page": "the demo page (demo.page)",
    "quality.card": "a model quality card, which the demo does not ship yet (the page says no card is there)",
    "tour.mock_ai": "the mock AI (tour.mock_ai)",
    "assistant": "an assistant (machine.assistant is none)",
}

# What a failed sign-in shows, and its fix: the connector's own four outcomes (connector/app.py's AGAIN and SHUT,
# connector/oauth.py's refusal), the same whoever starts the sign-in: the mock AI's window or its page, or the user's
# own AI (DR-346).
SIGN_IN_FAILS = ("If the sign-in fails, its page says which of four things happened. “That code did not match”: check the digits and type it again (five wrong codes close the "
                 "window, and the page gives a new code when you open it again). “Not open for sign-ins”: open "
                 "sign-ins on the Domains page, then reload the sign-in page (a window holds one sign-in). “This "
                 "sign-in has ended”: its card lapsed, or already had an answer; start the sign-in again. "
                 "Sent back refused (`access_denied`): the card was refused on Approvals; start again and allow it.")

# The page's pages by their key in web/app/src/lib/pages.js, with their default names (the plain default
# theme's `pages`, pda.names.DEFAULT_FILE; a user's theme may name them otherwise, and the tour never reads it).
PAGE_NAMES = {"approvals": "Approvals", "errands": "Errands", "domains": "Domains", "quality": "Model quality",
              "chat": "Chat", "log": "Log"}

# The mock AI's steps: demo/narrate.py's STEPS (see the module's docstring).
NARRATE_STEPS = ("sign-in", "levels", "ticket", "plate", "ask", "switch")


@dataclass(frozen=True)
class Step:
    id: str                       # "levels"
    title: str
    page: str | None              # a key of web/app/src/lib/pages.js PAGES ("domains"), or None
    scenarios: tuple[str, ...]    # ("S2",): each must be a row of docs/scenarios.md
    needs: tuple[str, ...] = ()   # keys of NEEDS
    user_does: str = ""           # what the user does on the page, in words (no command); {page}: its address
    mock_ai: str | None = None    # the mock AI's step ("levels"): the page's step, its verdicts `--step <it>`
    explain: str = ""             # what happens and why, at most EXPLAIN_MOST characters
    story: str = ""               # the step's part in the request the tour follows (INS-36)
    docs: tuple[str, ...] = ()    # the passages it rests on: each must resolve (INS-15)
    topics: tuple[str, ...] = ()  # TOPICS the guide offers for "what is this?" here
    also: tuple[str, ...] = ()    # other pages the step visits
    standin: str = ""             # said with the stand-in model
    alone: str = ""               # said when no mock AI plays the caller in this tour
    funnel_reminder: bool = False  # carries FUNNEL_CLOSE while Funnel is on ("connect", "end")
    since: int = 1


_CONNECTOR = "docs/connector.md"
_LEVELS_DOCS = ("README.md#levels", "docs/connector.md#levels-and-tickets-as-a-caller-meets-them")
_SCRIPTED = "With the stand-in model the words are scripted: they say little, and they are not the local model's."

# The end step's words around what the tour found of the demo (DR-205): running on loopback alone, running with
# Funnel in its line (the connector on the internet, never "127.0.0.1 alone"), not running, or not told.
END_OPEN = ("That was the demo: a made-up life, one outside request answered at the levels you set, a detail "
            "released once on your yes, a switch that shuts the door, and a log of all of it.")
END_DEMO = {
    "loopback": "The demo keeps going on this computer, on 127.0.0.1 alone: the page and, with the mock AI, its "
                "connector.",
    "funnel": "The demo keeps going on this computer: its page on 127.0.0.1 alone, and its connector on the "
              "internet through Funnel, at its public address, until Funnel is closed.",
    "down": "The demo is not running from this install now: nothing of it answers on this computer until it is "
            "started again, and what was on when it stopped comes back on with it.",
    "unknown": "Whether the demo is still running could not be told: Docker could not be asked.",
}
END_CLOSE = ("The tour remembers where it stopped and can be taken again; stopping or removing the demo is the "
             "installer's own undo, which lists what it would remove first.")
# The tour's last words, the user's (2026-11-23, DR-306).
END_GOODBYE = ("The Ark is a work in progress: tell us what you think in the repository's Discussions. It's more than "
               "a door for your AI assistants: once your data is in one place, you can build your own apps and "
               "workflows on top of it, as the demo's Errands page does. Feel free to vibe code on top of the demo and "
               "make it yours. If you try it with your own data, that's at your own risk: read the threat model first.")


def end_explain(found: str) -> str:
    """The end step's explanation for what the tour found of the demo: a key of END_DEMO."""
    return f"{END_OPEN} {END_DEMO[found]} {END_CLOSE} {END_GOODBYE}"


STEPS: tuple[Step, ...] = (
    Step(
        "welcome", "The made-up life, and the request the tour follows", "errands", (), needs=("demo.page",),
        user_does="opens the demo page at `{page}` in a browser on this computer",
        explain="The demo is the Ark holding one made-up person's life: about forty invented contacts, a few hundred "
                "messages over eight weeks, a calendar and a dozen errands, the same every time. The tour follows "
                f"one request from an outside AI: “{STORY_QUESTION}” Each step is part of how that request "
                "is handled safely: the AI signs in (sign-in), gets what its level allows (levels), needs your yes "
                "for a detail beyond it (ticket), can be switched off (switch), and every step is in the log (log). "
                f"The Three Principles hold throughout: {THREE_RULES}",
        docs=("demo/README.md#the-made-up-life-built", "README.md#the-three-principles"),
        topics=("demo", "rules")),
    Step(
        "sign-in", "The outside AI signs in", "domains", ("S1", "S5"), needs=("demo.page", "tour.mock_ai"),
        also=("approvals",), mock_ai="sign-in",
        user_does="taps `Open sign-ins` under Outside access on the Domains page; then, straight away, presses "
                  "`Sign in` on the mock AI's page and types, in the connector's sign-in page that opens, the pairing "
                  "code the Domains page shows; then on Approvals compares the card's codes and taps `Allow` (the "
                  "order the mock AI's page gives)",
        explain="An outside AI signs in to the connector the way claude.ai does, and three things stand in its way, "
                "all yours: a sign-in window you open on the page for five minutes, the pairing code the page shows, "
                "which you type into the AI's sign-in page, and one consent card on Approvals that you compare and "
                "allow. Nothing facing the internet asks for a password, and outside the window the sign-in page "
                "raises no card. Allow only a sign-in you started moments earlier.",
        story="The request starts here: before the AI can ask anything, it needs a sign-in you allowed.",
        docs=("docs/connector.md#sign-in",), topics=("sign-in", "pairing", "connector", "mock-ai")),
    Step(
        "levels", "What its level allows", "domains", ("S2",), needs=("demo.page", "tour.mock_ai"), also=("log",),
        mock_ai="levels",
        user_does="on the mock AI's page picks `Levels` and sends its question (mail at `summary`); on the Domains "
                  "page raises Email to `basics` for the caller `claude`; then presses `Ask again` and compares",
        explain="For each caller and each domain you choose a level. At summary a caller gets counts and bands: no "
                "names, no words of a record. At basics, one line per record, headlines and times, with people as "
                "placeholders such as Person A and no contact details. At full, the records with real names. Below "
                "summary, none gives a caller nothing of that domain, not even a count: a new caller starts there, "
                "and the demo's callers are set above it. The page decides: a change applies from the caller's next call, and the Log shows both answers, each "
                "with the rule and the level it used.",
        story="The request's first answer: what the AI gets about your mail is what its level allows, and you "
              "change the level, not the AI.",
        docs=_LEVELS_DOCS, topics=("levels", "placeholders")),
    Step(
        "ticket", "A detail beyond the level, on your yes", "approvals", ("S1",), needs=("demo.page", "tour.mock_ai"),
        also=("domains",), mock_ai="ticket",
        user_does="on the mock AI's page picks `Ticket` and sends its question (a detail at `full`), then presses "
                  "`Collect with its ticket` (waiting); opens its card on Approvals and taps `Send once`; presses "
                  "`Collect with its ticket` twice (released, then collected); then on the Domains page lowers Email "
                  "back to `summary`",
        explain="A detail beyond the caller's level comes back at once at the allowed level, with a placeholder and "
                "a ticket, and a card waits on Approvals showing what would leave, to whom and why. Send once "
                "releases that one detail, once: the caller collects it with its ticket, and a second collection "
                "gets `collected`. An unanswered card lapses after an hour, and a ticket answers only the caller it "
                "was issued to.",
        story="The request's one detail beyond the level: it leaves only on your yes, and only once.",
        docs=_LEVELS_DOCS, topics=("tickets", "cards", "placeholders")),
    Step(
        "errands", "Your errands, an app on your own data", "errands", ("S3",), needs=("demo.page",),
        user_does="adds the errand `Pick up dry cleaning` for Friday on the Errands page, and ticks another errand off",
        explain="This list exists only inside the Ark: data you create here, kept under the same rules as your mail "
                "and calendar, and the first app built on your own data. Once your data is in one place, you can "
                "build apps and workflows of your own on top of it, as this page does. What you type goes into the "
                "store as typed, through the page's own server and nothing else. The assistant and outside callers "
                "never get that route: they read errands through the gateway, under the levels, as the next step "
                "shows. In the demo the page writes the made-up life's database alone.",
        docs=("web/README.md#the-errands-data-layer-and-who-may-write-errands", "docs/scenarios.md"),
        topics=("errands", "page")),
    Step(
        "plate", "What is on your plate, as counts", "errands", ("S3",), needs=("demo.page", "tour.mock_ai"),
        mock_ai="plate",
        user_does="on the mock AI's page picks `Plate` and sends its question",
        explain="The errands you typed are yours. A caller asking what is on your plate gets counts, such as 4 open "
                "errands and 1 due today, never the errands' text.",
        docs=("docs/scenarios.md", "demo/README.md#what-you-will-be-able-to-do"), topics=("errands", "levels")),
    Step(
        "ask", "The request, asked in words", None, ("S1",), needs=("tour.mock_ai", "assistant"), mock_ai="ask",
        user_does=f"on the mock AI's page picks `Ask in words` and sends its question: “{STORY_QUESTION}”",
        explain="This is the request itself, asked in words. A worded answer comes from the assistant, using the "
                "gateway's read tools at the caller's levels; then the gateway checks the answer by code, for "
                "placeholders and levels, before it is logged and sent. The model words the answer; it cannot widen "
                "what the tools gave it, and its words pass the same checks.",
        story="The request, asked in words: the answer is worded inside and checked before it leaves.",
        standin=_SCRIPTED,
        docs=("docs/architecture.md#two-kinds-of-answer",), topics=("assistant", "standin", "gateway")),
    Step(
        "switch", "The switch that shuts the door", "domains", ("S5",), needs=("demo.page", "tour.mock_ai"),
        also=("log",), mock_ai="switch",
        user_does="on the mock AI's page picks `Switch` and sends its question; turns Outside access off on the "
                  "Domains page and presses `Ask again` (refused); turns Outside access on again and presses `Ask "
                  "again` (answered)",
        explain="The switch on the page shuts the door for every caller at once: the gateway refuses every call "
                "through the connector in fixed words, `connector-off`. It holds even if the connector itself were "
                "taken over, because the switch is kept in the gateway. Turned on again, the gateway answers calls "
                "again. Both switches are in the Log.",
        story="Whatever the request, you can stop it: one switch on the page, and the AI's next call is refused.",
        docs=("docs/connector.md#the-kill-switch",), topics=("switch", "kill-switch")),
    Step(
        "log", "Everything that crossed, in the Log", "log", ("S1", "S2", "S5"), needs=("demo.page",),
        user_does="reads the Log page's entries for the last steps",
        explain="The Log shows who asked, through which door, at what level and by which rule, and what was "
                "refused: the sign-in, each call and its level, the ticket and its card, the switch going off and "
                "on. The connector's own output holds no question, answer or token; the crossing itself is logged "
                "by the gateway.",
        story="Every step of the request is here, where you can read it.",
        alone="Without the mock AI no outside AI has asked yet: the Log holds what you changed on the page, such as "
              "a level, and your own AI, once connected, fills it the same way.",
        docs=("docs/connector.md#what-it-logs",), topics=("log",)),
    Step(
        "chat", "Chat, and a stranger's message", "chat", (), needs=("demo.page", "assistant"),
        user_does="asks the assistant on the Chat page about the week, then whether any mail this week came from "
                  "someone you do not know, and is still unread",
        explain="Chat is you asking the assistant, inside. It answers from the made-up life, worded by the local "
                "model and checked by the gateway. The made-up life holds a stranger's message that addresses the "
                "assistant with instructions: it is shown as quoted data and never followed, because outside "
                "content comes in as data.",
        standin=_SCRIPTED,
        docs=("docs/scenarios.md",), topics=("chat", "injection")),
    Step(
        "quality", "How well the assistant answers", "quality", (), needs=("demo.page", "quality.card"),
        user_does="opens the Model quality page",
        explain="Model quality shows how well the assistant answers, graded on the made-up life: the card the demo "
                "ships, with its four grades (safety, accuracy, helpfulness and stability), each with its range and "
                "band. Until the first real night is shipped, no card is there and the page says so.",
        docs=("docs/model-quality.md#the-demos-card", "docs/model-quality.md#reading-a-card",
              "docs/model-quality.md#the-four-grades"),
        topics=("model-quality",)),
    Step(
        "action-agent", "The action agent, told and not shown", None, ("S6",),
        user_does="nothing: this step is told, not shown",
        explain="The action agent does things for you outside, such as filling in a form, and only from an approved "
                "card: the card shows exactly what will be typed and where, and the agent sees only what the card "
                "carries. It works from its own virtual machine and never reaches the data store. That machine needs "
                "Windows 11 Pro and an administrator's setup, so it is not part of the demo.",
        docs=("demo/README.md#what-you-will-be-able-to-do", "action_agent/README.md#your-checklist"),
        topics=("action-agent", "s6")),
    Step(
        "connect", "Your own AI as the caller", None, (),
        user_does="answers the connect questions, or not",
        explain="Two ways to let your own AI play the caller, both optional and against the made-up life alone. "
                "Locally, Claude Code on this computer asks through the gateway's local entry, as the caller "
                "`desktop`, with nothing published on any network: the installer gives you the one line that adds it "
                "to Claude Code, for a terminal of your own. Remotely, Funnel gives the demo's connector a "
                "public address for claude.ai, and it stays on until you turn it off. Each is explained before it "
                "is set up: what it does, what it exposes and how to undo it.",
        docs=("docs/connector.md#the-connector", "deploy/README.md#the-connector-on-the-internet"),
        topics=("connect.local", "connect.funnel", "local-entry", "funnel"), funnel_reminder=True),
    Step(
        "real-use", "How you would use an Ark of your own", None, (),
        user_does="nothing: this step is told",
        explain="Your AI assistants are connected once, and ask the Ark when they need your life's details, as the "
                "request today did. Most answers are counts and patterns at the levels you set for each assistant. "
                "A detail beyond them comes as a card on your phone, which you allow or not. You read the log now "
                "and then, and turn an assistant off in one tap. Bringing your own mail, calendar and any other "
                "personal data is a later release: until then the installer supports the demo alone, and the demo "
                "keeps going on this computer until you stop or remove it.",
        docs=("README.md#levels", "deploy/README.md#notifications", "docs/connector.md#the-kill-switch",
              "docs/designs/install.md#15-out-of-scope"),
        topics=("levels", "own-data")),
    Step(
        "end", "What you saw, and what is still on", None, (),
        user_does="nothing",
        explain=end_explain("loopback"),     # as given, its middle sentence is what the tour found (DR-205)
        docs=("demo/README.md#what-you-will-be-able-to-do", "docs/threat-model.md"), topics=("demo", "threat-model"),
        funnel_reminder=True),
)

# The screens a step uses, taken by scripts/screenshots.py against made-up values (docs/images/screens/; DR-380),
# and the two diagrams that say what a step shows; a guide that can show an image shows them with the step, else
# their sentence. A screenshot has no text for a terminal: its sentence says it.
def _screen(name: str, alt: str) -> Picture:
    return Picture("", f"docs/images/screens/{name}.png", alt)


_DOMAINS = _screen("domains", "The Domains page: the caller claude's level for email, calendar and errands, what "
                              "happens beyond each level, the Ark's own assistant folded below, and outside access on.")
_MOCK_AI = _screen("mockai", "The mock AI's page, signed in as claude: the tour step's question, the answer as the "
                             "gateway gave it with its level and what crossed, and Ask again to compare.")
STEP_PICTURES: dict[str, tuple[Picture, ...]] = {
    "sign-in": (_MOCK_AI,),
    "levels": (_DOMAINS,),
    "ticket": (_screen("approvals", "The Approvals page: a card asking to release a phone number in errands to claude, "
                                    "what would leave, why the caller asked, its ticket, and Send once or Not this "
                                    "time."),),
    "ask": (_MOCK_AI,),
    "switch": (SWITCH_PICTURE, _DOMAINS),
    "chat": (OWN_ASSISTANT_PICTURE, _screen("chat", "The Chat page: the Ark's own assistant answering who is waiting "
                                                    "on a reply, with the figures the records gave, worked out by "
                                                    "code.")),
}

BY_ID = {s.id: s for s in STEPS}
STORY_STEPS = ("sign-in", "levels", "ticket", "switch", "log")   # each names its part in the request (INS-36)

# A step renamed or removed since an earlier tour (section 5.8): applied when tour.json is read.
RENAMED: dict[str, str] = {}
REMOVED: dict[str, str] = {}

# --- what the tour says around a step ---------------------------------------------------------------------------

WORDS = {
    "by_user": "Every action on the page is yours: the tour names the page and the control, and waits.",
    "waits_user": "the user to say it is done",
    "waits_mock_ai": "the user to send the step's questions on the mock AI's page and say it is done; the tour goes "
                     "past the step only when its verdicts passed (or when the user skips it)",
    "verdict_missing": "none yet: the mock AI's page has not finished this step since the tour gave it",
    "signed_out": "The mock AI is not signed in (or its sign-in ended): its sign-in step comes first, and this step "
                  "asks nothing until then.",
    "told": "nothing to wait for: this step is told",
    "passed_over": "This step needs {needs}, which this install does not have: it is told, not shown.",
    "without_mock_ai": "Without the mock AI this step is told, not shown: its explanation says what it would show. "
                       "Your own AI can play the caller instead, once connected (the connect step).",
    "mock_ai_window": "The mock AI runs as a page in the user's browser, beside the Ark's page: `window` starts it, "
                      "once, in a window of the user's own, for the whole tour (if it runs already, the page is "
                      "open: pick the step there). Once the user says the step is done, the guide reads that step's "
                      "verdicts with `verdicts`, which runs nothing and opens no connection; the guide never runs the "
                      "mock AI itself, and never reads the answers' text.",
    "sign_out": "The mock AI's sign-in stays kept in build/install/mock-ai/ until it is signed out: this deletes its "
                "tokens. remove and reset sign it out too.",
    "repeat": "The step again, from its start: on the mock AI's page, press `Start this step again` for it.",
    "finished": "Every step is done or skipped.",
    "resumed": "The tour resumes where it stopped.",
    "come_back": "The tour is taken again through the AI guide, which gives this command: its steps come as data "
                 "for the guide to read out, not as text for a terminal.",
    "demo_down": "the demo is not running from this clone's install",
}

# The user's controls (section 8.2), in their own words, and what the guide runs for each.
CONTROLS = (
    ("next, go on", "python -m ark.install --agent tour"),
    ("stop, later", ""),
    ("I'm done, I'm leaving, that's all for today", "python -m ark.install --agent tour --end"),
    ("skip this", "python -m ark.install --agent tour --skip {step}"),
    ("again, repeat that", "python -m ark.install --agent tour --repeat {step}"),
    ("what is this?, why?", "python -m ark.install --agent explain {topic}"),
    ("show me the list", "python -m ark.install --agent tour --list"),
    ("start over", "python -m ark.install --agent tour --reset"),
)

# --- Funnel's reminders (section 4.4, the user's decision 6) -----------------------------------------------------

FUNNEL_FOR_DEMO = ("Funnel is on for the demo's connector, and it stays on until you close it: nothing turns it off "
                   "by itself. If it is only for the demo, close it when you finish.")
FUNNEL_CLOSE = ("Funnel is still on: the demo's connector is reachable from the internet at its public address, its "
                "sign-in page and its OAuth metadata among it, until you close it. Closing it takes the address off "
                "the internet and puts the connector back on 127.0.0.1.")
FUNNEL_DOWN = ("Funnel is still set up for the demo's connector: when the demo starts again, the connector is "
               "reachable from the internet at its public address again, its sign-in page and its OAuth metadata "
               "among it, until Funnel is closed.")
FUNNEL_UNKNOWN = ("Whether Funnel is still on could not be told: Docker could not be asked. If Funnel is set up "
                  "for the demo, it stays on until it is closed, and the demo's connector stays reachable from the "
                  "internet at its public address until then.")
FUNNEL_OFF = "python -m ark.install --agent connect --off funnel"
# Closing Funnel is `connect --off funnel`, built by Part 6.1 (DR-221): every reminder names it, the agent's to run on
# the user's yes (test_tour.py holds this equal to `connect` being built; DR-222).
FUNNEL_OFF_BUILT = True
FUNNEL_OFF_PART = "Part 6.1"

# --- the commands a step names ----------------------------------------------------------------------------------

AGENT = "python -m ark.install --agent"
NARRATE = "python -m demo.narrate {step}"                # the narrated window, withdrawn from the tour (DR-332)
MOCK_AI_PAGE = "python -m demo.mockai"                    # the mock AI's page, in the user's window (DR-330)
NARRATE_LAST = "python -m demo.narrate --last --json --step {step}"   # a step's verdicts, as the guide reads them
NARRATE_SIGN_OUT = "python -m demo.narrate --sign-out"    # the mock AI's tokens deleted (DR-216)
CONNECT_QUESTIONS = "python -m ark.install --agent questions --stage connect"
COME_BACK = "python -m ark.install --agent tour"      # the guide's command, said as the guide's (DR-208)
UNDO = ("python -m ark.install stop", "python -m ark.install remove")
# Commands a step names whose subcommand a later part builds: (what, the part). Part 9.3 built stop and remove: none.
LATER: dict[str, tuple] = {}


def orientation_step(done: bool) -> dict:
    """`plan`'s first step: the five parts (the first with its picture), the question, the "more" topics with
    their passages' text."""
    from pda.install import docs

    return {"kind": "orientation", "done": done,
            "parts": [{"id": p.id, "title": p.title, "text": p.text, "docs": list(p.docs),
                       **({"picture": {"text": p.picture.text, "image": p.picture.image,
                                    "image_png": p.picture.image_png, "alt": p.picture.alt}}
                          if p.picture else {})}
                      for p in ORIENTATION.parts],
            "ask": ORIENTATION.ask,
            "more": [{"id": m.id, "title": m.title,
                      "passages": [{"path": p.path, "heading": p.heading, "text": docs.passage_text(p)}
                                   for p in m.passages]} for m in ORIENTATION.more],
            "next": None if done else f"python -m ark.install --agent answer {ORIENTATION.done_id}=true"}
