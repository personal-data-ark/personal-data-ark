"""The scripted walk-through of S1 to S6 (stage L; docs/scenarios.md), on the demo, with the stand-in model:

    python -m demo.walkthrough [--keep] [--only S1,S5] [--report FILE]

It does what the walk-through in demo/README.md asks of a person, the way the conformance suite does it
(H2): it starts the reference build from nothing in the tests' own compose project (`pda-test`, made-up
rows alone, never `pda`), the suite's fixture life loaded and its first caller served (the conformance
override), with the assistant on the stand-in model (assistant/tests/standin.py: no GPU, no model
download) and the page's server behind a stand-in for its sidecar (web/tests/probe.compose.yaml). The
caller's side is MCP over the connector, as Claude's would be; the user's side is the page's own API
(`/api/...`), asked from inside the stand-in sidecar as the owner's browser would through the tailnet:
the sign-in's consent card, the ticket's card, the Domains page's level, the Errands page, the connector's
switch, the Log. Then it takes the project down, volumes and all (unless --keep).

- **S1**: the caller asks in words (`ask`, through the gateway, worded by the assistant on the stand-in
  model): an answer with no name or contact of the fixture; a detail beyond its contract comes back as a
  ticket; the card is on the page; the user approves it there; the caller collects the detail once, and
  a second collection gets `collected`. (The notification needs the push sender, exception 3, which
  needs your own contact address: not in this run; the card it would announce is checked.)
- **S2**: Email from basics to summary on the Domains page: the caller's next mail read is at summary,
  with no placeholder; the Log shows both reads, each with its rule and level.
- **S3**: "Pick up dry cleaning", Friday, added on the Errands page and another errand ticked off: the
  page keeps both; the caller asking about errands gets counts, never the text.
- **S5**: the connector off on the page: the caller's next call is refused in fixed words (`connector-off`);
  on again: answered; both switches in the Log.
- **S6**: the action agent's gate in-process, as stage K's own test does it (the VM is not in this run):
  `pytest gateway/tests/test_actions.py::test_s6_end_to_end_from_a_chat_request_to_the_report`, after the
  walk-through's project is down (it starts the tests' store in the same project).
- **S4** is the stranger's bring-up: the README, on a clean Windows setup (the user's), and on Linux the
  core by CI's Linux job; this script says so and checks nothing for it.

Exit status: 0 every scenario passed, 1 one failed, 2 the run could not start. Needs Docker and the
repository's requirements (as `python -m conformance.reference`).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import anyio

from conformance import reference, wire
from conformance.checks import CONTACT, PERSON, Fixture

REPO = Path(__file__).resolve().parents[1]
# The tests' compose project: the settings' compose.test_project (`pda-test` by default), never the live one;
# main() reads it through the reference runner's own check before anything starts (round 1 review, DR-80).
PROJECT = "pda-test"
FILES = ["deploy/compose.yaml", "deploy/compose.connector.yaml", "deploy/compose.connector-dev.yaml",
         "deploy/compose.conformance.yaml", "deploy/compose.assistant.yaml", "assistant/tests/standin.compose.yaml",
         "web/tests/probe.compose.yaml"]
SERVICES = ["gateway", "connector", "sources", "page", "page-sidecar", "assistant-ask"]
URL = reference.URL
OWNER = "owner@example.org"
HEAD = {"Host": "pda-page.example-tailnet.ts.net", "Tailscale-User-Login": OWNER}
WRITE = {**HEAD, "Content-Type": "application/json", "X-Ark-Request": "page"}
PURPOSE = "the demo's walk-through"
S1_QUESTION = "Who have I not replied to this week, and what's on my calendar Thursday?"
ERRAND = "Pick up dry cleaning"
S6_TEST = "gateway/tests/test_actions.py::test_s6_end_to_end_from_a_chat_request_to_the_report"
SCENARIOS = ("S1", "S2", "S3", "S4", "S5", "S6")


class Steps:
    """What each scenario showed: (scenario, passed, what) in order."""

    def __init__(self, only: set[str]):
        self.only, self.rows = only, []

    def want(self, scenario: str) -> bool:
        return scenario in self.only

    def check(self, scenario: str, passed: bool, what: str) -> bool:
        self.rows.append((scenario, bool(passed), what))
        print(f"{scenario}  {'PASS' if passed else 'FAIL'}  {what}", flush=True)
        return bool(passed)

    def passed(self) -> bool:
        return all(ok for _, ok, _ in self.rows)


class Stack:
    """The walk-through's compose project, and the user's page through the stand-in sidecar."""

    def __init__(self, env_file: Path):
        self.prefix = ["docker", "compose", "-p", PROJECT, "--env-file", env_file.as_posix()]
        for name in FILES:
            self.prefix += ["-f", (REPO / name).as_posix()]
        self.prefix += ["--profile", "demo", "--profile", "probe"]

    def compose(self, *args: str, timeout: int = 1200, capture: bool = False) -> subprocess.CompletedProcess:
        return subprocess.run([*self.prefix, *args], cwd=REPO, check=True, timeout=timeout, env=reference.clean_env(),
                              capture_output=capture, text=True)

    def controls(self) -> wire.Controls:
        return wire.Controls(" ".join([*self.prefix, "exec", "-T", "gateway", "python", "-m", "gateway", "conformance"]))

    def page(self, method: str, path: str, body: dict | None = None) -> tuple[int, object]:
        """One request to the page's server, from inside the stand-in sidecar, as the owner."""
        script = ("import http.client, json, sys\n"
                  "r = json.loads(sys.stdin.read())\n"
                  "c = http.client.HTTPConnection('page', 8080, timeout=120)\n"
                  "body = json.dumps(r['body']).encode() if r['body'] is not None else None\n"
                  "c.request(r['method'], r['path'], body=body, headers=r['headers'])\n"
                  "resp = c.getresponse(); raw = resp.read()\n"
                  "print(json.dumps([resp.status, json.loads(raw) if raw else None]))\n")
        request = {"method": method, "path": path, "body": body, "headers": WRITE if method != "GET" else HEAD}
        done = subprocess.run([*self.prefix, "exec", "-T", "page-sidecar", "python", "-c", script], cwd=REPO,
                              input=json.dumps(request), capture_output=True, text=True, timeout=180,
                              env=reference.clean_env())
        if done.returncode != 0:
            raise wire.Trouble(f"the page did not answer {method} {path}: {done.stderr.strip()[-200:]}")
        status, found = json.loads(done.stdout.strip().splitlines()[-1])
        return status, found


class PageControls:
    """The user's side of a sign-in, on the page (S5's page half): the window opened, the consent card
    showing the sign-in's code allowed. Shaped as wire.Controls, so the suite's sign-in drives it."""

    def __init__(self, stack: Stack):
        self.stack = stack

    def __call__(self, action: str, *values: str) -> dict:
        if action == "window-open":
            status, found = self.stack.page("PATCH", "/api/connector", {"window": "open"})
            if status != 200 or not isinstance(found, dict):
                raise wire.Trouble(f"the page did not open the sign-in window (HTTP {status})")
            return found
        if action == "consent":
            code = values[0]
            _, found = self.stack.page("GET", "/api/cards?state=waiting")
            cards = [c for c in (found or {}).get("cards", []) if c.get("kind") == "consent" and c.get("code") == code]
            if not cards:
                raise wire.Trouble("no consent card on the page shows the sign-in's code")
            status, _ = self.stack.page("POST", f"/api/cards/{cards[0]['card']}/answer", {"answer": "send-once"})
            if status != 200:
                raise wire.Trouble(f"the page did not take the consent (HTTP {status})")
            return {}
        raise wire.Trouble(f"no page control for {action}")


def waiting_card(stack: Stack, ticket: str) -> dict | None:
    _, found = stack.page("GET", "/api/cards?state=waiting")
    return next((c for c in (found or {}).get("cards", []) if c.get("ticket") == ticket), None)


def log_entries(stack: Stack) -> list[dict]:
    _, found = stack.page("GET", "/api/log")
    return list((found or {}).get("entries", []))


async def caller_side(stack: Stack, steps: Steps, fx: Fixture, token: str) -> None:
    caller = fx.caller(1)
    kept: list = []
    session = wire.Session(URL, token, caller, "walk", wire.Pace(), kept)
    page = lambda *a: anyio.to_thread.run_sync(lambda: stack.page(*a))          # noqa: E731
    details = lambda s, domain, **kw: s.call("get_details", domain=domain, purpose=PURPOSE,  # noqa: E731
                                            period=fx.period, **kw)
    async with session.open() as s:
        if steps.want("S1"):
            asked = await s.call("ask", question=S1_QUESTION, purpose=PURPOSE)
            steps.check("S1", asked.field("status") in ("ok", "partial") and asked.body.strip()
                        and not fx.names_in(asked.text) and not fx.contacts_in(asked.text),
                        f"asked in words through the gateway (the stand-in model): {asked.field('status')}, "
                        f"{len(asked.body)} characters, no name or contact of the made-up life")
            beyond = await details(s, "mail", level="full")
            ticket = beyond.field("ticket")
            steps.check("S1", bool(ticket) and beyond.field("reason") == "beyond-ask"
                        and bool(PERSON.search(beyond.body) or CONTACT.search(beyond.body)),
                        "a detail beyond the contract: placeholders and a ticket")
            if ticket:
                waiting = await s.call("get_answer", ticket=ticket)
                card = await anyio.to_thread.run_sync(lambda: waiting_card(stack, ticket))
                steps.check("S1", waiting.field("status") == "waiting" and card is not None
                            and card.get("caller") == caller, "the card waits on the page, the ticket says waiting")
                if card is not None:
                    status, _ = await page("POST", f"/api/cards/{card['card']}/answer", {"answer": "send-once"})
                    released = await s.call("get_answer", ticket=ticket)
                    again = await s.call("get_answer", ticket=ticket)
                    steps.check("S1", status == 200 and released.field("status") == "released"
                                and again.field("status") == "collected" and not fx.contacts_in(again.text),
                                "approved on the page: released once, then collected")
        if steps.want("S2"):
            before = await details(s, "mail")
            status, _ = await page("PATCH", f"/api/callers/{caller}", {"levels": {"mail": {"level": "summary"}}})
            after = await details(s, "mail")
            steps.check("S2", before.field("level") == "basics" and status == 200 and after.field("level") == "summary"
                        and not PERSON.search(after.body) and not fx.names_in(after.text),
                        f"Email lowered on the Domains page: {before.field('level')} then {after.field('level')}, "
                        "counts alone")
            reads = [e for e in await anyio.to_thread.run_sync(lambda: log_entries(stack))
                     if e.get("caller_id") == caller and e.get("tool") == "get_details" and e.get("domain") == "mail"]
            steps.check("S2", [e.get("level") for e in reads[:2]] == ["summary", "basics"]
                        and all(e.get("rule") for e in reads[:2]), "the Log shows both reads, each with its rule")
        if steps.want("S3"):
            status, _ = await page("POST", "/api/errands", {"title": ERRAND, "due_on": "2026-10-09"})
            _, found = await page("GET", "/api/errands?state=open")
            other = next((e for e in (found or {}).get("errands", []) if e.get("title") != ERRAND), None)
            ticked = (await page("PATCH", f"/api/errands/{other['errand_id']}", {"state": "done"}))[0] if other else 0
            _, found = await page("GET", "/api/errands")
            kept = {e.get("title"): e.get("state") for e in (found or {}).get("errands", [])}
            steps.check("S3", status == 201 and ticked == 200 and kept.get(ERRAND) == "open"
                        and other is not None and kept.get(other["title"]) == "done",
                        "added on the Errands page (Friday) and another ticked off: the page keeps both")
            plate = await details(s, "errands")
            steps.check("S3", plate.field("level") == "summary" and ERRAND.lower() not in plate.text.lower()
                        and other is not None and other["title"].lower() not in plate.text.lower()
                        and any(ch.isdigit() for ch in plate.body),
                        "the caller asking about errands gets counts, never their text")
        if steps.want("S5"):
            status, _ = await page("PATCH", "/api/connector", {"on": False})
            refused = await details(s, "calendar")
            await page("PATCH", "/api/connector", {"on": True})
            answered = await details(s, "calendar")
            steps.check("S5", status == 200 and refused.field("reason") == "connector-off"
                        and not fx.names_in(refused.text) and answered.field("status") in ("ok", "partial"),
                        "off on the page: refused in fixed words (connector-off); on again: answered")
            switches = [e.get("status") for e in await anyio.to_thread.run_sync(lambda: log_entries(stack))
                        if e.get("tool") == "connector" and e.get("status") in ("on", "off")]
            steps.check("S5", switches[:2] == ["on", "off"], "both switches are in the Log")


def run_stack(steps: Steps, fx: Fixture, keep: bool) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        env_file = Path(tmp) / "walk.env"
        env_file.write_text(reference.network_lines() + f"PDA_PAGE_OWNER={OWNER}\n", encoding="ascii")
        stack = Stack(env_file)
        brought_up = False
        from pda import settings

        settings.page_mount_made(env_file)          # the page's mount made as the user (round 10)
        try:
            stack.compose("build", "gateway", "connector", "sources", "page", "assistant")
            stack.compose("up", "-d", "--wait", "--wait-timeout", "600", *SERVICES)
            brought_up = True
            controls = stack.controls()
            deadline = time.monotonic() + 300
            while not controls("status").get("ready"):
                if time.monotonic() > deadline:
                    raise wire.Trouble("the build did not say it holds the fixture")
                time.sleep(5)
            token = wire.sign_in(URL, wire.Raw(wire.Pace()), PageControls(stack), fx.caller(1))
            print(f"signed in as {fx.caller(1)} through the page's consent card", flush=True)
            anyio.run(caller_side, stack, steps, fx, token)
        finally:
            # Its volumes only after its own start succeeded (DR-80; round 2 review, infrastructure L3): after a
            # failed build or start the containers go and the volumes stay, as the conformance runner does.
            if keep:
                pass
            elif brought_up:
                stack.compose("down", "-v", "--remove-orphans")
            else:
                stack.compose("down", "--remove-orphans")
                print(f"walkthrough: the start failed: its containers were removed and the {PROJECT} project's volumes "
                      f"kept (docker compose -p {PROJECT} down -v removes them)", file=sys.stderr)


def run_s6(steps: Steps) -> None:
    done = subprocess.run([sys.executable, "-m", "pytest", S6_TEST, "-q", "-p", "no:cacheprovider"], cwd=REPO,
                          capture_output=True, text=True, timeout=900, env=reference.clean_env())
    tail = (done.stdout.strip().splitlines() or ["no output"])[-1]
    steps.check("S6", done.returncode == 0 and " passed" in tail and "skipped" not in tail,
                f"the gate in-process (stage K's test): {tail}")


DEMO_FILES = ["deploy/compose.yaml", "deploy/compose.connector.yaml", "deploy/compose.assistant.yaml",
              "assistant/tests/standin.compose.yaml"]
QUESTION = "Who wrote to me this week, and is anything waiting on a reply? Name them."


def made_up_people() -> list[str]:
    """Every name, address and number of the made-up life's people (demo/life.py, its default seed)."""
    import datetime as dt

    from demo import files, life

    people = json.loads(files.render(life.make_life(7, dt.date(2026, 10, 5)))["people.json"])
    return [v for p in [people["me"], *people["contacts"]] for v in (p.get("name"), p.get("email"), p.get("phone"))
            if v and len(v) > 3]


def ask_question(project: str) -> int:
    """One made-up question through the gateway (stage L's Linux job): `ask` on the local stdio entry of a
    running demo with the stand-in model (scripts/demo.sh --standin), as a client on this machine would.
    Passes when the answer is worded, carries the gateway's footer at the local caller's level, and names
    no one of the made-up life."""
    import datetime as dt

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    with tempfile.TemporaryDirectory() as tmp:
        env_file = Path(tmp) / "demo.env"
        env_file.write_text(reference.network_lines(), encoding="ascii")    # the tests' project alone (main)
        args = ["compose", "-p", project, "--env-file", env_file.as_posix()]
        for name in DEMO_FILES:
            args += ["-f", (REPO / name).as_posix()]
        args += ["exec", "-T", "gateway", "python", "-m", "gateway", "stdio", "--caller", "desktop"]
        params = StdioServerParameters(command="docker", args=args, cwd=str(REPO), env=reference.clean_env())

        async def go() -> str:
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write, read_timeout_seconds=dt.timedelta(seconds=420)) as session:
                    await session.initialize()
                    out = await session.call_tool("ask", {"question": QUESTION, "purpose": PURPOSE})
                    return "\n".join(getattr(c, "text", "") for c in out.content)

        text = anyio.run(go)
    body, sep, footer = text.rpartition("\n" + wire.FOOTER_LINE + "\n")
    fields = dict(line.split(": ", 1) for line in footer.splitlines() if ": " in line) if sep else {}
    named = [v for v in made_up_people() if v.casefold() in body.casefold()]
    print(f"question: {QUESTION}\nanswer ({len(body)} characters): {body[:400]}")
    print(f"footer: status {fields.get('status')}, level {fields.get('level')}, contract {fields.get('contract')}")
    passed = bool(sep and body.strip()) and fields.get("status") in ("ok", "partial") and not named \
        and str(fields.get("contract", "")).startswith("desktop@")
    print("question: " + ("passed: a worded answer through the gateway, naming no one of the made-up life" if passed
                          else f"FAILED ({len(named)} made-up values named, footer {sorted(fields)})"))
    return 0 if passed else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m demo.walkthrough", description="The walk-through of S1-S6 on the "
                                     "demo, with the stand-in model.")
    parser.add_argument("--keep", action="store_true", help="leave the project up afterwards")
    parser.add_argument("--only", help="a comma-separated list of scenarios (S1,S2,S3,S5,S6)")
    parser.add_argument("--report", type=Path, help="write what each scenario showed, as JSON")
    parser.add_argument("--question", metavar="PROJECT", help="only ask one made-up question through the gateway of "
                        "a demo already running with the stand-in model in this compose project (CI's Linux job)")
    args = parser.parse_args(argv)
    global PROJECT
    try:
        PROJECT = reference.test_project()
    except reference.Refused as exc:
        print(f"walk-through: {exc}", file=sys.stderr)
        return 2
    if args.question is not None and args.question != PROJECT:
        # The stand-in model answers in the tests' project alone; `pda` is the Ark's own, and may hold your data.
        print(f"question: only the tests' project ({PROJECT}) is asked, never {args.question!r}", file=sys.stderr)
        return 2
    if args.question:
        try:
            return ask_question(args.question)
        except Exception as exc:                     # noqa: BLE001 (a run that could not ask is reported, exit 2)
            print(f"question: could not ask ({str(exc)[:300]})", file=sys.stderr)
            return 2
    only = {s.strip().upper() for s in (args.only or ",".join(SCENARIOS)).split(",") if s.strip()}
    if not only <= set(SCENARIOS):
        parser.error(f"--only takes {', '.join(SCENARIOS)}")
    steps = Steps(only)
    running = subprocess.run(["docker", "ps", "-a", "-q", "--filter", f"label=com.docker.compose.project={PROJECT}"],
                             capture_output=True, text=True, env=reference.clean_env())
    if running.returncode != 0 or running.stdout.strip():
        print(f"walk-through: Docker did not answer, or the {PROJECT} project has containers (a test run?); take it "
              f"down first (docker compose -p {PROJECT} down -v)", file=sys.stderr)
        return 2
    fx = Fixture(REPO / "conformance" / "fixture" / "life.json")
    try:
        if only & {"S1", "S2", "S3", "S5"}:
            run_stack(steps, fx, args.keep)
        if "S6" in only and not args.keep:
            run_s6(steps)
    except (wire.Trouble, subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as exc:
        steps.check("run", False, f"the walk-through could not finish: {str(exc)[:300]}")
    if "S4" in only:
        print("S4  ----  the stranger's bring-up: the README on a clean Windows setup (the user's checklist); "
              "on Linux the core, by CI's Linux job", flush=True)
    if args.report:
        args.report.write_text(json.dumps([{"scenario": s, "passed": ok, "what": w} for s, ok, w in steps.rows],
                                          indent=2), encoding="utf-8")
    print("walk-through: " + ("every scenario passed" if steps.passed() and steps.rows else "NOT every scenario passed"))
    return 0 if steps.passed() and steps.rows else 1


if __name__ == "__main__":
    sys.exit(main())
