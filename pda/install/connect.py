"""`connect --off`: an option taken down, and what it replaced started again (docs/designs/install.md, sections 4.4
and 5.3; Part 6.1, DR-221, DR-227).

`connect --off funnel` takes the demo's connector off the internet, in this order:

1. the made-up life and the tie, as every writing command asks them (`pda` must be this install's, by its record,
   its compose files and its volumes; a `pda` it cannot tie is never touched);
2. the node first, by what Docker shows (`docker ps --all` by compose's labels, whatever the files or the draft
   say): the off recorded in the draft as asked (`funnel_off_asked`, so `check --containers` names the node until
   it is gone), then each node container stopped (`docker stop`: the address is off the internet from that moment)
   and removed (`docker rm`), and Docker asked again: a node still listed is `connect.sidecar-left`, not done
   (exit 1), and the draft's answers still say Funnel is on (DR-227);
3. only then the files: `connect.funnel` answered no, and Funnel's own answers (`tunnel.tailnet`,
   `tunnel.connector_hostname`, `connect.clients`) dropped from the draft, then `apply`: no public address is left
   in `settings.yaml` or `deploy/.env` (the tailnet's name, the user's own, goes with it);
4. while the running line holds the Funnel override: the running line taken down with its own files (`down
   --remove-orphans`, never a volume: the `connector` network's fixed addresses differ between the two connector
   overrides; a `down` that fails or leaves anything stops it there, DR-228), then the line without Funnel brought
   up (the connector on 127.0.0.1:7405 again with the mock AI, else on the demo's internal networks alone), the
   gateway's health held to demo as `start` holds it, and the node's absence checked again.

Anything that stops it after something has changed is not done (exit 1), never a refusal (DR-230): a rerun picks
up where it stopped.

It keeps the key's file and the node's identity (the `connector-tailscale` volume), so turning Funnel on again needs
no new key; `remove --everything` (Part 9.3) removes both. The node, its tag and its policy in the tailnet, and the
connector in an AI's settings, are the user's, named and never touched. It never runs a Tailscale command.

`connect --off local` is Part 7.1's, with `connect.local`.
"""

from __future__ import annotations

from pda.install import engine, manifest, record, start

OPTIONS = ("local", "funnel")


def _facts() -> manifest.Facts:
    from pda.install import check
    return check.facts_cached()


def run(args, clone: engine.Clone, draft: engine.Draft, current: engine.SettingsFile, r) -> None:
    what = getattr(args, "off", None)
    if what not in OPTIONS:
        raise engine.Refusal("refused.bad-argument", command="connect",
                             why="connect takes --off local or --off funnel; an option is set up by answer, apply and "
                                 "start")
    if what == "local":
        raise engine.Refusal("refused.not-built", command="connect --off local", part="Part 7.1")
    seen, _ = start.tied(clone)
    running = start.listed_files(seen)
    on_line = start.has_funnel(running)
    answered = draft.answers.get("connect.funnel") is True
    env = start.compose_env(current.loaded, engine.values(draft.answers, _facts()))
    there = start.nodes(clone, env)                 # what Docker shows, whatever the files or the draft say
    r.data = {"stopped": [], "started": [], "cleared": [], "line": None, "addresses": {}, "services": []}
    if not (on_line or answered or there or draft.funnel_off_asked):
        r.add("connect.off-already")
        return
    # 2. the node first: off the internet from this moment; the answers say Funnel on until it is gone
    if there:
        if not draft.funnel_off_asked:
            draft.funnel_off_asked = True
            engine.write_draft(clone, draft)
        _remove(clone, there, env)
        r.data["stopped"] = [start.SIDECAR]
    try:
        _rest(clone, draft, current, running, on_line, r)
    except engine.Refusal as exc:
        exc.exit = 1                    # something has changed: not done, never a refusal (DR-230)
        raise
    except record.Unknown as exc:
        raise engine.Refusal("install.unknown", exit=1, project=record.PROJECT, why=str(exc)) from None


def _remove(clone: engine.Clone, there: list[dict], env: dict) -> None:
    """Each node container stopped, then removed, by its name in `pda` (the tie holds), and Docker asked again:
    `connect.sidecar-left`, not done, while any is still listed (DR-227)."""
    names = [n["name"] for n in there if n["name"]]
    for verb in ("stop", "rm"):
        try:
            done = record.docker(verb, *names, cwd=clone.root, env=env, check=False, timeout=180)
        except record.Unknown as exc:
            raise engine.Refusal("connect.sidecar-left", exit=1, state=f"its {verb} did not answer: {exc}") from None
        if done.returncode != 0:
            said = (done.stderr or "").strip().splitlines()
            raise engine.Refusal("connect.sidecar-left", exit=1,
                                 state=f"its {verb} failed: {said[-1][:200] if said else done.returncode}")
    try:
        left = start.nodes(clone, env)
    except record.Unknown as exc:
        raise engine.Refusal("connect.sidecar-left", exit=1, state=f"Docker could not be asked again: {exc}") from None
    if left:
        raise engine.Refusal("connect.sidecar-left", exit=1, state=f"{left[0]['state']}, after its stop and removal")


def _rest(clone: engine.Clone, draft: engine.Draft, current: engine.SettingsFile, running: list[str], on_line: bool,
          r) -> None:
    """Steps 3 and 4: the files, then the line without Funnel; the node is gone."""
    cleared = [q.id for q in manifest.QUESTIONS if q.ask_if == "funnel_chosen" and q.id in draft.answers]
    draft.answers = {k: v for k, v in draft.answers.items() if k not in cleared}
    draft.answers["connect.funnel"] = False
    draft.funnel_off_asked = False
    draft.explained.pop("connect.funnel", None)     # on again, its explanation is handed out again (DR-232)
    engine.write_draft(clone, draft)
    done = engine.apply(clone, draft, _facts())
    r.found += done.pop("findings")
    chosen = engine.values(draft.answers, _facts())
    loaded = engine.settings_file(clone, draft).loaded or current.loaded
    new = start.line(chosen, loaded)
    r.data.update(cleared=cleared, line=new.shown())
    stopped = bool(r.data["stopped"])
    if not on_line:
        r.add("connect.funnel-off", done=("its node was stopped and removed; " if stopped else "")
              + "the demo was not running with it, so nothing else was stopped; its files no longer name it, and "
                "the next start brings the connector up without it")
        r.add("connect.user-side")
        return
    env = start.compose_env(loaded, chosen)
    start.switch_down(clone, running, new.files, env, r.found)
    rec = record.read(clone.root) or record.new(clone.root)
    before = start.tied(clone)[0]
    up = start.bring_up(clone, rec, new, env, new.services, before)
    start.demo_or_down(clone, new, env)
    start.succeeded(up, "docker compose up")
    left = start.nodes(clone, env)
    if left:
        raise engine.Refusal("connect.sidecar-left", exit=1, state=f"{left[0]['state']}, after the line came up")
    r.data["started"] = list(new.services)
    r.data["addresses"] = new.addresses()
    r.data["services"] = start.states(clone, new, env)
    r.add("connect.funnel-off", done=("its node was stopped and removed, and the connector " if stopped
                                      else "the line with Funnel was taken down, and the connector ")
          + ("answers on 127.0.0.1 again, for the mock AI" if new.publishes.get("connector")
             else "is back on the demo's internal networks alone"))
    for name, address in new.addresses().items():
        if address:
            r.add("start.address", what=start.PUBLISHED[name], address=address)
    r.add("connect.user-side")
