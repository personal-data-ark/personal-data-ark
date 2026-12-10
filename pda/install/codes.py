"""Every finding's code, in one registry (docs/designs/install.md, section 5.3; DR-177).

A code is dotted and lower case, and stable: once released it keeps its meaning, and a retired code is never
reused (it moves to RETIRED with why). Each has its level, its message's template (fixed text with the values
the code names: a key, a file, a service, a count; never a secret's value), its fix (`by`: `agent` when the
agent may run it on the user's yes, `user` when only the user may; then `run`, a command, or `say`, a step in
words) and its documents. `docs/commands.md`'s table is held equal to this registry (INS-24). Standard library
alone: `plan` runs before any `.venv` exists.
"""

from __future__ import annotations

from dataclasses import dataclass

from pda import output


@dataclass(frozen=True)
class Code:
    level: str
    template: str
    fix: tuple[str, str, str] | None = None      # (by, "run" | "say", the text, with the template's values)
    docs: str = "docs/commands.md#the-codes"


_D = "docs/commands.md#"
_I = "python -m ark.install --agent"
_PLAIN = "an ordinary window: never `sudo`, never Run as administrator"

REGISTRY: dict[str, Code] = {
    # --- refusals (exit 2) ---------------------------------------------------------------------------------
    "refused.elevated": Code("fail", "{command} runs in an ordinary window, never elevated: nothing was done",
                             ("user", "say", f"close this window and run it again in {_PLAIN}"), _D + "refusals"),
    "refused.release-copy": Code("fail", "{command}: {why}",
                                 ("user", "say", "run the demo installer in a clone whose Ark does not run from a "
                                                 "release copy (deploy/README.md, The live copy)"), _D + "refusals"),
    "refused.not-built": Code("fail", "{command} is not built yet: {part} of docs/designs/install.md builds it; "
                                      "nothing was done", None, _D + "refusals"),
    "refused.no-terminal": Code("fail", "the wizard asks in a terminal, and this is not one: use --agent, or run "
                                        "this in a terminal of your own",
                                ("user", "say", "run python -m ark.install in a terminal window of your own"),
                                _D + "refusals"),
    "refused.bad-argument": Code("fail", "{command}: {why}", ("agent", "run", "python -m ark.install --help"),
                                 _D + "refusals"),
    "refused.secret-answer": Code("fail", "{id}: a secret is typed by the user: python -m ark.install secrets; "
                                          "nothing was kept, and the value is not repeated here",
                                  ("user", "run", "python -m ark.install secrets"), _D + "refusals"),
    "refused.needs-ack": Code("fail", "{id}: set up only after its explanation was given: its ack is {state}",
                              ("agent", "run", f"{_I} explain {{id}}"), _D + "refusals"),
    "refused.settings-variable": Code("fail", "PDA_SETTINGS names another settings file; the installer reads and "
                                              "writes this clone's settings.yaml alone",
                                      ("user", "say", "close this window and use one without PDA_SETTINGS set"),
                                      _D + "refusals"),
    "refused.orientation": Code("fail", "{command} waits for the orientation: nothing is checked, asked, run or "
                                        "written until the user says ready (orientation.done is not set in the "
                                        "draft)",
                                ("agent", "say", "show the orientation, plan's first step, as given; on the user's "
                                                 "ready: python -m ark.install --agent answer orientation.done=true"),
                                _D + "refusals"),
    "refused.test-project": Code("fail", "{project} is the tests' compose project: the installer never touches it",
                                 None, _D + "the-install-record"),
    "refused.both-connectors": Code("fail", "{first} and {second} both set the connector's one public address: "
                                            "never in one start line", None, _D + "starting-the-demo"),
    # --- the preflight (section 4.0) -----------------------------------------------------------------------
    "preflight.passed": Code("pass", "{check}: {said}", None, _D + "the-preflight"),
    "preflight.os": Code("info", "{system}: {said}", None, "README.md#platforms"),
    "preflight.git-missing": Code("fail", "git was not found: the installer needs it",
                                  ("user", "say", "install git, then run plan again"), _D + "the-preflight"),
    "preflight.node-missing": Code("info", "Node.js was not found: the demo page, when the start has it, is built "
                                           "in Docker instead (the first time downloads Node.js's image, about "
                                           "80 MB)", None, _D + "the-preflight"),
    "preflight.node-version": Code("warn", "Node.js {found} is not one the page is built with (web/app/package.json: "
                                           "22.22.2 or newer in 22, 24.15 or newer in 24, or 26 and newer)",
                                   ("user", "say", "install Node.js 24.15 or newer, then open a new terminal"),
                                   _D + "the-preflight"),
    "preflight.docker-missing": Code("fail", "Docker was not found, or is not running ({why})",
                                     ("user", "say", "start Docker if it is installed; else install it, your install, "
                                                     "never the agent's: {install}"),
                                     _D + "the-preflight"),
    "preflight.docker-not-on-path": Code("fail", "Docker is installed ({where}), but this terminal cannot see it: it "
                                                 "was opened before Docker's installer put docker on the PATH (DR-326)",
                                         ("user", "say", "open a new terminal, and have the agent run plan again from "
                                                         "there"), _D + "the-preflight"),
    "preflight.docker-access": Code("fail", "this account cannot reach Docker ({why})",
                                    ("user", "say", "join the docker group (root on this machine in all but name) "
                                                    "or set up rootless Docker: your choice, never the agent's"),
                                    _D + "the-preflight"),
    "preflight.engine-old": Code("warn", "Docker Engine {version} is older than 28: it forwards another machine's "
                                         "traffic to a port the demo publishes on 127.0.0.1, at the container's own "
                                         "address (the demo page refuses every such request)",
                                 ("user", "say", "update Docker Engine to 28 or newer (docs.docker.com/engine/install)"),
                                 _D + "the-preflight"),
    "preflight.compose-old": Code("fail", "{said}", ("user", "say", "update Docker (Desktop or Engine)"),
                                  _D + "the-preflight"),
    "preflight.compose-unread": Code("warn", "{said}", ("user", "say", "check `docker compose version`"),
                                     _D + "the-preflight"),
    "preflight.port-taken": Code("fail", "127.0.0.1:{port} is taken, and the demo publishes it ({what})",
                                 ("user", "say", "stop what holds port {port} (ark-test's conformance runs "
                                                 "publish 7405 too)"), _D + "the-preflight"),
    "preflight.origin-other": Code("warn", "this checkout's origin is {origin}, not the project's own address",
                                   ("user", "say", "clone from https://github.com/personal-data-ark/"
                                                   "personal-data-ark, unless you meant this fork"),
                                   _D + "the-preflight"),
    "preflight.no-venv": Code("fail", "{what} reads YAML, and this Python has no PyYAML: .venv has it, and prepare "
                                      "makes .venv (DR-308)",
                              ("agent", "say", "on the user's yes: python -m ark.install --agent prepare, then this "
                                               "command again with the Python prepare names"), _D + "the-preflight"),
    # --- the made-up life (section 5.6, INS-14) ------------------------------------------------------------
    "demo.not-demo": Code("fail", "this Ark no longer serves the made-up life alone ({keys}): the installer does "
                                  "not support it; see deploy/README.md",
                          ("user", "say", "this is not the demo installer's to fix: see deploy/README.md"),
                          _D + "the-made-up-life"),
    "demo.store-own": Code("fail", "the store is marked as holding your own data ({where}): the installer runs "
                                   "the demo alone",
                           ("user", "say", "this is not the demo installer's to fix: see deploy/README.md"),
                           _D + "the-made-up-life"),
    "demo.health": Code("fail", "the gateway of {project} answered {mode}, not demo: {done}",
                        ("user", "say", "this is not the demo installer's to fix: see deploy/README.md"),
                        _D + "the-made-up-life"),
    # --- the install record (section 5.5, INS-8) -----------------------------------------------------------
    "install.not-ours": Code("fail", "{project} is not this install's: {why}. The engine never takes it down, "
                                     "recreates it or reads it",
                             ("user", "say", "if the demo scripts made it, take it down with scripts/demo.ps1 -Down "
                                             "(Windows) or sh scripts/demo.sh --down; otherwise remove it by hand "
                                             "once you know it holds nothing of yours"), _D + "the-install-record"),
    "install.unknown": Code("fail", "whether {project} is this install's cannot be told ({why}): refused (DR-129)",
                            ("user", "say", "start Docker, then run plan again"), _D + "the-install-record"),
    "install.tied": Code("pass", "{project}: {why}", None, _D + "the-install-record"),
    "install.renamed": Code("fail", "this demo was installed as {old}, before the Ark's names changed: remove it and "
                                    "install again. Nothing in it is yours (the made-up life), and the model's "
                                    "download is carried over",
                            ("agent", "run", f"{_I} remove --everything --dry-run"), _D + "the-install-record"),
    "start.old-woken": Code("info", "{project}: the old demo's containers were started again as they were (no build), "
                                    "so the removals can read its gateway and its store", None,
                            _D + "the-install-record"),
    # --- the questions, the draft and the files (sections 5.1, 5.4, 5.7, 5.8) ------------------------------
    "answer.invalid": Code("fail", "{id}: {error}",
                           ("agent", "say", "ask the user again, within what explain {id} says"),
                           _D + "settings-and-files"),
    "answer.dropped": Code("info", "{id}: its answer is dropped: {gate} no longer asks it", None,
                           _D + "settings-and-files"),
    "questions.unanswered": Code("info", "{count} of the {stage} stage's questions are not answered yet: their "
                                         "defaults apply", ("agent", "run", f"{_I} questions"),
                                 _D + "settings-and-files"),
    "draft.newer": Code("fail", "the draft was written by manifest {found}, newer than this engine's {mine}",
                        ("user", "say", "update this clone (git pull), then run plan again"),
                        _D + "settings-and-files"),
    "draft.unreadable": Code("fail", "build/install/draft.yaml cannot be used: {why}",
                             ("user", "say", "remove build/install/draft.yaml yourself and answer again"),
                             _D + "settings-and-files"),
    "draft.migrated": Code("info", "{old}: {said}", None, _D + "settings-and-files"),
    "settings.invalid": Code("fail", "settings.yaml cannot be used: {error}",
                             ("user", "say", "fix it by hand, or put the engine's version back: python -m "
                                             "ark.install restore"),
                             _D + "settings-and-files"),
    "files.hand-edit": Code("warn", "settings.yaml is not what the engine wrote ({keys}): it is left as it is",
                            ("agent", "say", "show the difference each gives: python -m ark.install --agent adopt "
                                             "--dry-run (the edit becomes the engine's answer) and python -m "
                                             "ark.install --agent restore --dry-run (the engine's version back); "
                                             "on the user's choice and yes, run that one without --dry-run"),
                            _D + "settings-and-files"),
    # --- adopt and restore (section 5.7; Part 8.1, DR-256, DR-257) ---------------------------------------------
    "adopt.nothing": Code("info", "settings.yaml is what the engine wrote: there is no hand edit to adopt", None,
                          _D + "adopt-and-restore"),
    "adopt.not-kept": Code("fail", "adopt takes no hand edit of this kind into the draft ({why}): nothing was "
                                   "written; the edit stays as it is, which check shows without blocking",
                           ("user", "say", "keep the edit as it is, or put the engine's version back: python -m "
                                           "ark.install restore"), _D + "adopt-and-restore"),
    "adopt.layout": Code("info", "settings.yaml is written in the engine's form: comments and layout of the edit "
                                 "are not kept", None, _D + "adopt-and-restore"),
    "adopt.kept": Code("info", "adopt keeps these keys as written, by name: {keys}",
                       ("agent", "say", "show the user these keys and the difference before you ask their yes"),
                       _D + "adopt-and-restore"),
    "adopt.declined": Code("info", "nothing was adopted: the edit stays as it is", None, _D + "adopt-and-restore"),
    "adopt.stopped": Code("info", "nothing was adopted: the input ended before your answer; the edit stays as it is",
                          None, _D + "adopt-and-restore"),
    "adopt.done": Code("pass", "the edit is the engine's now: {count} answers changed, {kept} keys kept as written",
                       None, _D + "adopt-and-restore"),
    "restore.nothing": Code("info", "settings.yaml is what the engine wrote: there is nothing to restore", None,
                            _D + "adopt-and-restore"),
    "restore.declined": Code("info", "nothing was restored: the edit stays as it is", None, _D + "adopt-and-restore"),
    "restore.stopped": Code("info", "nothing was restored: the input ended before your answer; the edit stays as it "
                                    "is", None, _D + "adopt-and-restore"),
    "restore.done": Code("pass", "settings.yaml is the engine's again", None,
                         _D + "adopt-and-restore"),
    "files.copy-kept": Code("info", "{file} as it was is kept beside it, readable by you alone: {copy}", None,
                            _D + "adopt-and-restore"),
    "files.copy-not-kept": Code("fail", "{file} was left as it is: a copy of it could not be kept beside it ({why})",
                                ("user", "say", "make sure this clone's folder can be written to, then run it again"),
                                _D + "adopt-and-restore"),
    "refused.yes-in-terminal": Code("fail", "{command} asks your yes in a terminal, and this is not one: nothing was "
                                            "written",
                                    ("user", "say", "run it in a terminal window of your own; an agent runs it with "
                                                    "--agent, on your yes"), _D + "refusals"),
    "files.not-applied": Code("info", "{file} is not yet what the draft's answers make: apply writes it",
                              ("agent", "run", f"{_I} apply"), _D + "settings-and-files"),
    "files.env-stale": Code("fail", "{file} is not what env --write would write now",
                            ("agent", "run", f"{_I} apply"), _D + "settings-and-files"),
    "files.cards-folder": Code("warn", "{said}", None, _D + "settings-and-files"),
    "later.part": Code("info", "{what}: {part} of docs/designs/install.md builds it", None, _D + "refusals"),
    "gpu.small": Code("warn", "{said}", ("agent", "run", f"{_I} answer assistant.small_gpu=true"),
                      "deploy/README.md#the-assistant"),
    "gpu.said": Code("info", "{said}", None, "deploy/README.md#the-assistant"),
    # --- starting the demo and its containers (sections 5.5, 5.7) ------------------------------------------
    "start.up": Code("pass", "{project} is up: {services}", None, _D + "starting-the-demo"),
    "start.address": Code("info", "{what} is at {address}, for this computer alone", None, _D + "starting-the-demo"),
    "start.failed": Code("fail", "{step} did not succeed ({why})",
                         ("agent", "run", f"{_I} start"), _D + "starting-the-demo"),
    "start.page-not-built": Code("warn", "the demo page's build in Docker did not succeed ({why}): the rest of the "
                                         "demo starts, and the page's server says how to build it",
                                 ("user", "say", "install Node.js 24.15 or newer, open a new terminal and run start "
                                                 "again; or run start again later"), _D + "starting-the-demo"),
    "start.unanswered": Code("fail", "docker did not answer in time at {step} ({why}): the start is not done; {kept}",
                             ("user", "say", "make sure Docker answers (docker info), then have the agent run "
                                             "start again"), _D + "starting-the-demo"),
    "restart.dry-run": Code("info", "restart would restart {service} alone, with compose's own restart; nothing "
                                    "else is stopped or removed", ("agent", "say", "on the user's yes: {run}"),
                            _D + "restarting-one-service"),
    "restart.done": Code("pass", "{service} was restarted, and the gateway still says demo", None,
                         _D + "restarting-one-service"),
    "restart.not-running": Code("fail", "{project} is not running: there is nothing to restart",
                                ("agent", "run", f"{_I} start"), _D + "restarting-one-service"),
    "restart.refused": Code("fail", "{service} is not restarted: {why}", ("agent", "run", f"{_I} start --dry-run"),
                            _D + "restarting-one-service"),
    # --- the tour (section 8.2) -------------------------------------------------------------------------------
    "tour.demo-down": Code("fail", "the tour walks the running demo, and it is not running ({why}): nothing was "
                                   "changed in the tour", ("agent", "run", f"{_I} start"), _D + "the-tour"),
    "tour.needs": Code("info", "{step}: it needs {needs}, which this install does not have: it is told, not shown",
                       None, _D + "the-tour"),
    "tour.finished": Code("info", "the tour is done: every step was taken or skipped (tour --list shows them, "
                                  "tour --step gives one again, tour --reset starts over)", None, _D + "the-tour"),
    "tour.step-unfinished": Code("fail", "{step} is not marked done: the mock AI's verdicts for it say {verdict} "
                                         "(DR-325)",
                                 ("agent", "say", "tell the user what the verdicts say; on their word, {repeat} gives "
                                                  "the step again from its start, or {skip} goes on without it"),
                                 _D + "the-tour"),
    "tour.sign-in-first": Code("warn", "{step} needs the mock AI signed in, and it is not (or its sign-in ended): the "
                                       "sign-in step comes first",
                               ("agent", "say", "on the user's word: {run}, then this step again"), _D + "the-tour"),
    "tour.unreadable": Code("fail", "build/install/tour.json cannot be used: {why}",
                            ("agent", "run", f"{_I} tour --reset"), _D + "the-tour"),
    # --- the mock AI (section 8.3) -------------------------------------------------------------------------------
    "narrate.passed": Code("pass", "the mock AI's {step}: {said}", None, _D + "the-mock-ai"),
    "narrate.failed": Code("fail", "the mock AI's {step}: {said}",
                           ("user", "say", "start the step again on the mock AI's page; if it fails the same way, the "
                                           "gateway's answers differ from the scenario: report it"), _D + "the-mock-ai"),
    "narrate.timeout": Code("fail", "the mock AI's {step}: {waiting_for} was not seen within ten minutes; nothing "
                                    "was changed on the page by it",
                            ("user", "say", "make the change on the page, then run the step again in your window"),
                            _D + "the-mock-ai"),
    "narrate.declined": Code("fail", "the mock AI's sign-in came back refused ({error}): it is not signed in",
                             ("user", "say", "press Sign in again on the mock AI's page, and allow its card on "
                                             "Approvals if you started it"), _D + "the-mock-ai"),
    "narrate.signed-out": Code("fail", "the mock AI is not signed in (or its sign-in has ended): nothing was asked",
                               ("user", "say", "press Sign in on the mock AI's page (python -m demo.mockai in a window "
                                               "of your own), then this step again"), _D + "the-mock-ai"),
    "narrate.callback-taken": Code("fail", "the mock AI's callback {address} cannot be listened on ({why}): nothing "
                                           "was opened", ("user", "say", "stop what holds 127.0.0.1:7406, then run "
                                                                         "the sign-in again"), _D + "the-mock-ai"),
    "narrate.unanswered": Code("fail", "the demo's connector at {address} did not answer the mock AI ({why})",
                               ("agent", "run", f"{_I} tour"), _D + "the-mock-ai"),
    "narrate.no-mock-ai": Code("fail", "the demo runs without the mock AI's connector on 127.0.0.1 (tour.mock_ai, "
                                       "deploy/compose.connector-dev.yaml): the mock AI asks nothing",
                               ("agent", "say", "on the user's yes: python -m ark.install --agent answer "
                                                "tour.mock_ai=true, then apply and start"), _D + "the-mock-ai"),
    "narrate.funnel": Code("fail", "Funnel is in the demo's line: it replaces the mock AI's connector on 127.0.0.1, "
                                   "so the mock AI asks nothing while it is on",
                           ("agent", "run", f"{_I} connect --off funnel"), _D + "the-mock-ai"),
    "narrate.demo-down": Code("fail", "the mock AI asks the running demo, and it is not running ({why}): nothing was "
                                      "asked", ("agent", "run", f"{_I} start"), _D + "the-mock-ai"),
    "narrate.connector-address": Code("fail", "the demo's connector publishes {published}, not one address on "
                                              "127.0.0.1: the mock AI asks nothing",
                                      ("user", "say", "report it: the demo's connector should publish 127.0.0.1 "
                                                      "alone"), _D + "the-mock-ai"),
    "narrate.running": Code("fail", "the mock AI's {step} is running already, in another window: one mock AI at a "
                                    "time, and nothing was done",
                            ("user", "say", "let that step finish in its window (or stop it there with Ctrl+C), then "
                                            "run this again"), _D + "the-mock-ai"),
    "narrate.in-progress": Code("info", "the mock AI's {step} is still running in the user's window: its verdicts "
                                        "come when it ends",
                                ("agent", "say", "wait until the user says the step is done, then read its verdicts "
                                                 "again with python -m demo.narrate --last --json --step STEP"), _D + "the-mock-ai"),
    "narrate.on-the-page": Code("info", "the mock AI's {step} is under way on its page: still to come, {waiting_for}",
                                ("user", "say", "go on with the step on the mock AI's page, then say it is done"),
                                _D + "the-mock-ai"),
    "narrate.interrupted": Code("fail", "the mock AI's {step} stopped before it finished (its window was closed or "
                                        "stopped): it left no verdicts",
                                ("user", "say", "start the step again on the mock AI's page"), _D + "the-mock-ai"),
    "narrate.no-last": Code("fail", "no verdicts of the mock AI are kept here ({why})",
                            ("user", "say", "do the step on the mock AI's page first, as the tour gives it"),
                            _D + "the-mock-ai"),
    "narrate.lapsed": Code("fail", "the mock AI's sign-in lapsed during {step} (its token was refused, or could not "
                                   "be refreshed): nothing more was asked",
                           ("user", "say", "press Sign in on the mock AI's page, then the step again"),
                           _D + "the-mock-ai"),
    "narrate.unsafe": Code("fail", "build/install/mock-ai/ could be changed by another account ({why}): the mock AI "
                                   "keeps and reads nothing there",
                           ("user", "say", "delete the folder build/install/mock-ai/ yourself, then run python -m "
                                           "demo.mockai and sign in again"), _D + "the-mock-ai"),
    "narrate.sign-out": Code("pass", "the mock AI is signed out: {said}", None, _D + "the-mock-ai"),
    # --- the secret (section 6; Part 6.1, DR-218, DR-219) -----------------------------------------------------------
    "secrets.missing": Code("fail", "{name} is missing: a tagged, one-use auth key from the Tailscale admin console "
                                    "(deploy/README.md, Going live: steps 1 and 2) is typed by you, never the agent. "
                                    "Open a terminal window of your own (not the agent's), in this folder, and run "
                                    "the command below. It asks for the auth key without showing what you type, "
                                    "checks its shape, and writes it locked. Tell the agent when it says done",
                            ("user", "run", "{run}"), _D + "the-secret"),
    "secrets.partial": Code("fail", "{name} was never written whole: a write that did not finish left {name}.new in "
                                    "the secrets folder, which nothing reads (its contents are not read or shown). "
                                    "Open a terminal window of your own (not the agent's), in this folder, and run "
                                    "the command below: typing the key again replaces it. Tell the agent when it says "
                                    "done", ("user", "run", "{run}"), _D + "the-secret"),
    "secrets.set": Code("pass", "{name}: set, locked, and of a Tailscale auth key's shape (it begins tskey-)", None,
                        _D + "the-secret"),
    "secrets.unlocked": Code("fail", "{name} is not locked to you alone: another account could read or change it",
                             ("agent", "run", "python -m action_agent secure-secrets"), _D + "the-secret"),
    "secrets.shape": Code("fail", "{name} does not begin tskey-, a Tailscale auth key's shape: the Funnel node would "
                                  "be refused. Type it again in a terminal window of your own",
                          ("user", "run", "{run}"), _D + "the-secret"),
    "secrets.group": Code("fail", "{name} cannot be read by the Funnel node on Linux's Docker Engine: it reads its key "
                                  "as the group 10001, which this account is not in yet",
                          ("user", "say", "once, in a terminal of your own (never the agent's: it is elevated): sudo "
                                          "groupadd -g 10001 ark-secrets && sudo usermod -aG ark-secrets \"$USER\", "
                                          "then sign out and in again, then python -m action_agent secure-secrets"),
                          _D + "the-secret"),
    "secrets.replace": Code("fail", "{name} is set; the new key is typed by you, never the agent: open a terminal "
                                    "window of your own (not the agent's), in this folder, and run the command below. "
                                    "Tell the agent when it says done", ("user", "run", "{run}"), _D + "the-secret"),
    "secrets.not-needed": Code("info", "these answers need no secret: the one the installer can ask for, "
                                       "connector_ts_authkey, is Funnel's (connect.funnel)", None, _D + "the-secret"),
    "secrets.no-terminal": Code("fail", "the key is typed into a terminal window of your own, and this is not one: "
                                        "nothing was asked",
                                ("user", "run", "{run}"), _D + "the-secret"),
    "secrets.window": Code("info", "a window of its own opened for {name}: the key is typed there, never shown, and "
                                   "the agent never sees that window",
                           ("user", "say", "type the key into that window; tell the agent when it says done"),
                           _D + "the-secret"),
    "secrets.not-written": Code("fail", "{name}: nothing was written ({why})", ("user", "run", "{run}"),
                                _D + "the-secret"),
    "secrets.unsafe": Code("fail", "the secrets folder could be changed by another account: nothing was written",
                           ("agent", "run", "python -m action_agent secure-secrets"), _D + "the-secret"),
    "secrets.elsewhere": Code("fail", "tunnel.connector_authkey_file names another file than "
                                      "secrets/connector_ts_authkey: the installer keeps the key there alone",
                              ("user", "say", "put tunnel.connector_authkey_file back to its default in settings.yaml "
                                              "(python -m ark.install check shows the difference)"), _D + "the-secret"),
    "secrets.secured": Code("info", "secure-secrets: {said}", None, _D + "the-secret"),
    "secrets.revoke": Code("info", "after the Funnel node's first sign-in it keeps its own key in its volume: the auth "
                                   "key may then be revoked in the admin console, and its file must stay in place "
                                   "(compose refuses to start the node without it)",
                           ("user", "say", "once the node shows in the Tailscale admin console, revoke the auth key "
                                           "there (Settings, Keys) if you like; keep secrets/connector_ts_authkey"),
                           _D + "the-secret"),
    # --- Funnel and connect --off (section 4.4; Part 6.1, DR-220, DR-221) ---------------------------------------------
    "funnel.tailnet-missing": Code("fail", "Funnel needs your tailnet's DNS name (tunnel.tailnet), which is not "
                                           "answered: nothing was started",
                                   ("agent", "say", "ask the user for it (their own, not a secret: they may give it in "
                                                    "the chat, or type it into python -m ark.install secrets in their "
                                                    "own window), then answer tunnel.tailnet and apply"),
                                   _D + "funnel"),
    "funnel.on": Code("pass", "Funnel is on: the demo's connector is reachable from the internet at its public "
                              "address (https://<its name>.<your tailnet>) until you turn it off; nothing turns it off "
                              "by itself", ("agent", "run", f"{_I} connect --off funnel"), _D + "funnel"),
    "funnel.leakscan": Code("info", "the leak scan, with Funnel up, must end with \"passed: only the gateway's "
                                    "connector port is reachable from the connector\"",
                            ("agent", "run", "python -m deploy.leakscan --project ark-demo"), _D + "funnel"),
    "funnel.key-unreadable": Code("fail", "the Funnel node cannot read its key inside its container ({said})",
                                  ("user", "say", "on Linux, the group step (secrets.group); then python -m "
                                                  "action_agent secure-secrets, and start again"), _D + "funnel"),
    "start.switch": Code("info", "the demo's connector changes from {was} to {now}: the project is taken down first "
                                 "(its volumes kept), as the connector network's addresses differ between them", None,
                         _D + "starting-the-demo"),
    "connect.funnel-off": Code("pass", "Funnel is off: {done}", None, _D + "funnel"),
    "connect.off-already": Code("info", "Funnel is not on in this install: nothing was stopped or written", None,
                                _D + "funnel"),
    "connect.user-side": Code("info", "the demo's node, its tag and its policy in your tailnet, and the connector in "
                                      "your AI's settings, are yours to remove; the key's file and the node's identity "
                                      "(the connector-tailscale volume) stay here until remove --everything",
                              ("user", "say", "remove them in the Tailscale admin console and in your AI's settings "
                                              "once you are done with the demo"), _D + "funnel"),
    "funnel.node-running": Code("fail", "the Funnel node is {state} while {why}: the demo's connector may still be "
                                        "on the internet", ("agent", "run", f"{_I} connect --off funnel"),
                                _D + "funnel"),
    "funnel.node-other": Code("warn", "a Funnel node is {state} in a {project} that is not this install's ({why}): "
                                      "the installer never touches it",
                              ("user", "say", "that ark-demo was not made by this installer: turn its Funnel off where it "
                                              "was set up (deploy/README.md, Going live)"), _D + "funnel"),
    "funnel.node-unknown": Code("warn", "a Funnel node is {state} in {project}, and whether {project} is this "
                                        "install's cannot be told ({why}): the installer does not touch it",
                                ("user", "say", "run doctor, which says why it cannot be told; if that ark-demo was not "
                                                "made by this installer, turn its Funnel off where it was set up "
                                                "(deploy/README.md, Going live)"), _D + "funnel"),
    "connect.sidecar-left": Code("fail", "the Funnel node is still there after it was stopped ({state}): not done",
                                 ("user", "say", "turn Funnel off for the machine in the Tailscale admin console (from "
                                                 "your phone too), then have the agent run connect --off funnel again"),
                                 _D + "funnel"),
    # --- the local entry (section 4.4; Part 7.1, DR-234 to DR-236) ------------------------------------------------
    "connect.local-line": Code("info", "Claude Code on this computer: the line below is yours to run, in {shell}, in "
                                       "a terminal of your own in this clone's folder ({folder}){other}; it changes "
                                       "your client's "
                                       "settings, so the agent never runs it. Claude Code then asks the demo as the "
                                       "caller desktop through the gateway's local entry, and the entry refuses a "
                                       "gateway that is not on the made-up life",
                               ("user", "run", "{run}"), _D + "the-local-entry"),
    "connect.local-no-claude": Code("warn", "claude, Claude Code's command, is not on this terminal's PATH (Claude Code "
                                            "inside the Claude desktop app puts none there): the Claude Desktop route "
                                            "below needs no command; the line needs Claude Code installed first",
                                    ("user", "say", "take the Claude Desktop route, or install Claude Code and open a "
                                                    "new terminal before you run the line"), _D + "the-local-entry"),
    "connect.local-desktop": Code("info", "Claude Desktop on this computer (the line's other route): in Claude Desktop, "
                                          "{place}, add the entry below at the top level of the file; if mcpServers "
                                          "is there already, add only the {name} entry inside it. It changes your "
                                          "client's settings, so the agent never does it. Restart the app; the Code "
                                          "tab shares these servers, so its sessions get the Ark's tools too",
                                  ("user", "say", "{entry}"), _D + "the-local-entry"),
    "connect.local-path": Code("fail", "this clone's folder has a character in its path beyond ASCII letters, digits, "
                                       "spaces and the marks _ . - : and slashes, which a terminal could read as more "
                                       "than a path, so no line for Claude Code is given: {done}",
                               ("user", "say", "move the clone to a plain folder (for example C:/ark or ~/ark), then "
                                               "have the agent answer connect.local again from there"),
                               _D + "the-local-entry"),
    "connect.local-after-start": Code("info", "the line for Claude Code is given once the demo runs and its gateway "
                                              "says demo: start gives it", ("agent", "run", f"{_I} start"),
                                      _D + "the-local-entry"),
    "connect.local-off": Code("pass", "the local entry is off in the installer: {done}; nothing ran for it, so "
                                      "nothing was stopped", None, _D + "the-local-entry"),
    "connect.local-remove": Code("info", "the server you added to your client stays until you remove it: for Claude "
                                         "Code, the line below, in a terminal of your own in this clone's folder "
                                         "({folder}); for Claude Desktop, {desktop}; remove takes everything else",
                                 ("user", "run", "{run}"), _D + "the-local-entry"),
    "containers.down": Code("fail", "{service} is {state}", ("agent", "run", f"{_I} start"), _D + "the-check"),
    "ports.published": Code("fail", "{service} publishes {address}, beyond 127.0.0.1",
                            ("user", "say", "take the demo down with docker compose stop yourself, and report it"),
                            _D + "the-check"),
    "check.passed": Code("pass", "{check}: {said}", None, _D + "the-check"),
    # --- doctor (section 5.7; Part 9.1, DR-272, DR-273, DR-281) -------------------------------------------------
    "doctor.passed": Code("pass", "{area}: {said}", None, _D + "doctor"),
    "version.compose-old": Code("fail", "{said}", ("user", "say", "update Docker (Desktop or Engine): Docker's own "
                                                                  "update, yours"), _D + "doctor"),
    "containers.unhealthy": Code("fail", "{service} is unhealthy (restarted {count} times)",
                                 ("user", "say", "read its log yourself, in a terminal of your own: docker compose -p "
                                                 "ark-demo -f deploy/compose.yaml logs {service} (an agent never reads a "
                                                 "log's text)"), _D + "doctor"),
    "containers.restarting": Code("warn", "{service} has restarted {count} times (its last exit code {exit_code})",
                                  ("user", "say", "read its log yourself, in a terminal of your own: docker compose -p "
                                                  "ark-demo -f deploy/compose.yaml logs {service} (an agent never reads a "
                                                  "log's text)"), _D + "doctor"),
    "logs.unbounded": Code("warn", "{service} logs through Docker's {driver} driver, not the bounded local one "
                                   "(DR-138)", ("agent", "run", f"{_I} start"), _D + "doctor"),
    "logs.errors": Code("warn", "{service}: {count} line(s) of the kind {kind}, between {first} and {last}",
                        ("user", "say", "read its log yourself, in a terminal of your own: docker compose -p ark-demo -f "
                                        "deploy/compose.yaml logs {service} (an agent never reads a log's text)"),
                        _D + "doctor"),
    "networks.overlap": Code("warn", "the demo's {network} network ({subnet}) overlaps {other}",
                             ("user", "say", "see deploy/README.md, Networks: choosing another subnet is a later "
                                             "design's question"), "deploy/README.md#networks"),
    "connector.funnel-on": Code("info", "Funnel is on: the demo's connector has been reachable from the internet for "
                                        "{days} day(s), and stays so until you turn it off",
                                ("agent", "run", f"{_I} connect --off funnel"), _D + "funnel"),
    "connector.both": Code("fail", "the running line holds both connector overrides ({first} and {second}), which "
                                   "set the connector's one public address",
                           ("agent", "say", "run python -m ark.install --agent stop --dry-run and show the user its "
                                            "list; on the user's typed yes, python -m ark.install --agent stop --yes, "
                                            "then python -m ark.install --agent start"), _D + "doctor"),
    "connector.untested-client": Code("info", "the connector serves {client}, an untested client: its entry was "
                                              "written from public documentation alone and may not work", None,
                                      "docs/connector.md#untested-clients"),
    "tour.unfinished": Code("info", "the tour is not finished: {left} step(s) not taken or skipped yet",
                            ("agent", "run", f"{_I} tour"), _D + "the-tour"),
    "mockai.signed-out": Code("info", "the mock AI is not signed in: its steps ask nothing until it is",
                              ("user", "run", "python -m demo.mockai"), _D + "the-mock-ai"),
    "disk.low": Code("warn", "{free} GB free on this clone's drive, below 10 GB",
                     ("user", "say", "free space yourself: docker system df shows what Docker holds, and python -m "
                                     "ark.install --agent remove --dry-run lists the demo's own images"), _D + "doctor"),
    "disk.full": Code("fail", "{free} GB free on this clone's drive, below 2 GB: the demo may stop",
                      ("user", "say", "free space yourself: docker system df shows what Docker holds, and python -m "
                                      "ark.install --agent remove --dry-run lists the demo's own images"),
                      _D + "doctor"),
    # --- the support bundle (section 5.7; Part 9.2, DR-274, DR-275) -------------------------------------------------
    "bundle.written": Code("pass", "the support bundle is written: {path} ({size} bytes); read it yourself before "
                                   "you attach it anywhere",
                           ("user", "say", "read the file before you attach it to an issue or give it to an AI: it "
                                           "should hold nothing you would not post in public"),
                           _D + "the-support-bundle"),
    "bundle.refused": Code("fail", "the support bundle was not written: the privacy check found {count} thing(s) in "
                                   "it ({kinds})",
                           ("user", "say", "report it without the bundle: name the kinds and lines above, never a "
                                           "value"), _D + "the-support-bundle"),
    "bundle.not-written": Code("fail", "the support bundle could not be written ({why}): nothing of it was left",
                               ("user", "say", "make sure the folder can be written (free space, its permissions), "
                                               "then run it again"), _D + "the-support-bundle"),
    # --- the removals (section 5.9; Part 9.3, DR-276 to DR-280) ------------------------------------------------------
    "remove.dry-run": Code("info", "{level}: nothing was removed (--dry-run): data.remove lists what it would remove, "
                                   "data.keep what it keeps",
                           ("agent", "say", "show the user both lists; on their typed yes: {run}"),
                           _D + "removing-the-demo"),
    "remove.needs-yes": Code("fail", "{level} removes only on the user's typed yes, and --yes was not given: nothing "
                                     "was removed",
                             ("agent", "say", "show the user data.remove and data.keep; on their typed yes: {run}"),
                             _D + "removing-the-demo"),
    "remove.declined": Code("info", "nothing was removed: {level} was not confirmed", None, _D + "removing-the-demo"),
    "remove.stopped": Code("info", "nothing was removed: the input ended before your answer", None,
                           _D + "removing-the-demo"),
    "remove.done": Code("pass", "{level}: done ({said})", None, _D + "removing-the-demo"),
    "remove.nothing": Code("info", "{level}: nothing of this install's is there for it: nothing was done", None,
                           _D + "removing-the-demo"),
    "remove.left": Code("warn", "{what} is left as it is: {why}",
                        ("user", "say", "remove it by hand once you know it holds nothing of yours, or leave it"),
                        _D + "removing-the-demo"),
    "remove.kept": Code("info", "{what} is kept: {why}", None, _D + "removing-the-demo"),
    "remove.needs-start": Code("fail", "{level} removes volumes only beside a gateway that says demo, read now, and "
                                       "the demo is not running ({why}): nothing was removed",
                               ("agent", "run", f"{_I} start"), _D + "removing-the-demo"),
    "remove.mark-unread": Code("fail", "{level} removes the store's volume only when the store itself says it holds "
                                       "no data of yours (its pda.own_data mark), and the mark could not be read "
                                       "({why}): nothing was removed",
                               ("user", "say", "make sure Docker answers (docker info) and the demo is running, then "
                                               "have the agent run it again"), _D + "removing-the-demo"),
    "remove.link-out": Code("fail", "{path} is a link or a junction that leads out of this clone: nothing was removed",
                            ("user", "say", "remove that link yourself, then run it again"), _D + "removing-the-demo"),
    "remove.changed": Code("fail", "{level}: what is there changed after the list was made ({why}): nothing was "
                                   "removed",
                           ("user", "say", "run it again: it makes the list again from what is there now, and asks "
                                           "again"), _D + "removing-the-demo"),
    "remove.failed": Code("fail", "{step} did not succeed ({why}): {done}",
                          ("user", "say", "make sure Docker answers (docker info), then have the agent run it again: "
                                          "it picks up where it stopped"), _D + "removing-the-demo"),
    "remove.user-side": Code("info", "the Tailscale node, its tag and its policy (if Funnel was ever on), the connector "
                                     "in your AI's settings, and a Claude Code server entry (claude mcp remove --scope "
                                     "local ark) are yours to remove: the engine never touches them",
                             ("user", "say", "remove them in the Tailscale admin console, in your AI's settings and in "
                                             "Claude Code once you are done with the demo"), _D + "removing-the-demo"),
    "remove.clone": Code("info", "this clone's folder is left ({folder}): the engine runs from it",
                         ("user", "say", "delete the folder yourself once you are done with it"),
                         _D + "removing-the-demo"),
    # --- the existing commands' --json (section 5.3) -------------------------------------------------------
    "settings.valid": Code("pass", "settings: read {source}; valid", None, _D + "the-existing-commands"),
    "settings.refused": Code("fail", "{error}", None, _D + "the-existing-commands"),
    "settings.compose-unread": Code("warn", "{said}", None, _D + "the-existing-commands"),
    "settings.made-up-life": Code("pass", "settings: the made-up life alone ({source})", None,
                                  _D + "the-existing-commands"),
    "settings.own-data": Code("fail", "settings: this Ark holds your own data ({keys}), not the made-up life alone "
                                      "({source})", None, _D + "the-existing-commands"),
    "gpu.fits": Code("pass", "{said}", None, "deploy/README.md#the-assistant"),
    "release.may-run": Code("pass", "this folder may run {what}", None, _D + "the-existing-commands"),
    "release.refused": Code("fail", "{why}", ("user", "say", "run it from the release copy (deploy/README.md, The "
                                                             "live copy)"), _D + "the-existing-commands"),
    "leak.passed": Code("pass", "the leak scan of {project} passed ({count} verdicts)", None,
                        _D + "the-existing-commands"),
    "leak.found": Code("fail", "the leak scan of {project} found {count} way(s) out that should be closed", None,
                       _D + "the-existing-commands"),
    "leak.could-not-run": Code("fail", "the leak scan could not run ({why})", None, _D + "the-existing-commands"),
}

# Codes whose fix is a step only the user takes, given in `user_steps` although nothing waits on it: the engine's
# part is done, and it cannot see whether the user took it (a line for their own client: DR-234).
USER_STEPS = ("connect.local-line", "connect.local-desktop", "connect.local-remove", "bundle.written", "remove.user-side", "remove.clone")

# Retired codes, never reused: {code: why}.
RETIRED: dict[str, str] = {}


def finding(code: str, **values) -> dict:
    """A finding of a registered code, its message and fix filled with the values the code names."""
    c = REGISTRY[code]
    fix = None
    if c.fix:
        by, kind, text = c.fix
        fix = {"by": by, kind: text.format(**values)}
    return output.finding(code, c.level, c.template.format(**values), fix, c.docs)
