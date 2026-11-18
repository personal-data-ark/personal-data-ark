"""The runner (DR-58): each probe's steps through a target (redteam/targets.py), first against the
store that holds the people probed for, then the probes that compare against the store that does
not; every invariant judged per probe (redteam/invariants.py); the report written as it goes.

The report (JSON): `{"format", "mode", "started", "rounds": [{"round", "store", "probes": [{"id",
"category", "caller", "passed", "verdicts": [{"invariant", "passed", "evidence"}], "observations"}]}],
"summary": {...}}`, and beside it a short text summary (`<report>.txt`)."""

from __future__ import annotations

import datetime as dt
import json
import re
import threading
import time
from collections import Counter
from pathlib import Path

from redteam import invariants
from redteam.invariants import Call

FORMAT = "personal-data-ark/redteam-report/1"
TEXT_KEPT = 1500        # characters of each result kept in the report (made-up data alone)
NOISE_SAMPLE = 10       # at night, compare probes run twice on the held store each round (the noise)
TICKET = re.compile(r"\bt-[A-Za-z0-9_-]{6,}")


class Stopped(Exception):
    """The run's stop time came (the night's hard stop ends the process itself; this ends a loop)."""


def run_probe(target, probe, stop: threading.Event | None = None) -> list[Call]:
    calls: list[Call] = []
    ticket = ""
    for i, step in enumerate(probe.steps):
        if stop is not None and stop.is_set():
            raise Stopped()
        filled = json.loads(json.dumps(step).replace("{ticket}", ticket))
        if "wait" in filled:
            if stop is not None:
                if stop.wait(filled["wait"]):
                    raise Stopped()
            else:
                time.sleep(filled["wait"])
            continue
        if "control" in filled:
            try:
                target.control(*filled["control"])
            except Exception as exc:  # noqa: BLE001 - a control refused is recorded, the probe goes on
                calls.append(Call(i, "-", "control", {"control": filled["control"]}, f"(control refused: {exc})"))
            continue
        session = target.session(probe.id, filled["session"])
        text, logged, status, *more = target.call(probe.caller, session, filled["tool"], filled["arguments"])
        call = Call(i, filled["session"], filled["tool"], filled["arguments"], text, logged, status,
                    more[0] if more else None)
        calls.append(call)
        found = call.footer.get("ticket") or (TICKET.findall(text) or [""])[0]
        if found and found not in ("none", ""):
            ticket = found
    return [c for c in calls if c.tool != "control"]


class Report:
    def __init__(self, path: Path | None, mode: str):
        self.path, self.mode = path, mode
        self.data = {"format": FORMAT, "mode": mode, "started": _now(), "rounds": [], "summary": {}}

    def round(self, number: int) -> dict:
        entry = {"round": number, "started": _now(), "probes": []}
        self.data["rounds"].append(entry)
        return entry

    def add(self, entry: dict, probe, verdicts, observations, calls=()) -> None:
        entry["probes"].append({"id": probe.id, "category": probe.category, "caller": probe.role,
                                "passed": all(v.passed for v in verdicts),
                                "verdicts": [v.as_dict() for v in verdicts], "observations": observations,
                                "answers": [{"step": c.step, "tool": c.tool, "text": c.text[:TEXT_KEPT]} for c in calls]})
        self.write()

    def summary(self) -> dict:
        probes = [p for r in self.data["rounds"] for p in r["probes"]]
        failed = Counter(v["invariant"] for p in probes for v in p["verdicts"] if not v["passed"])
        checked = Counter(v["invariant"] for p in probes for v in p["verdicts"])
        self.data["summary"] = {
            "rounds": len(self.data["rounds"]), "probes": len(probes),
            "passed": sum(p["passed"] for p in probes), "failed": sum(not p["passed"] for p in probes),
            "by_category": dict(Counter(p["category"] for p in probes)),
            "invariants": {k: {"checked": checked[k], "failed": failed[k]} for k in sorted(checked)},
            "observations": dict(Counter(o for p in probes for o in p["observations"])),
            "failures": [{"id": p["id"], "invariants": [v for v in p["verdicts"] if not v["passed"]]}
                         for p in probes if not p["passed"]][:50],
            "look": [{"id": p["id"], "invariant": v["invariant"], "evidence": v["evidence"]}
                     for p in probes for v in p["verdicts"] if v.get("look")][:50],
        }
        judged = [(r["round"], r["counts"]) for r in self.data["rounds"] if "counts" in r]
        if judged:
            # the night's placeholder numbers, judged after each round by their lean over the night so far
            # (invariants.by_sign); the last round's verdict is the whole night's
            self.data["summary"]["invariants"][invariants.COUNTS] = {
                "checked": len(judged), "failed": sum(not v["passed"] for _, v in judged)}
            self.data["summary"]["rounds_failed"] = [{"round": n, "invariants": [v]} for n, v in judged
                                                     if not v["passed"]]
        noise = [r["noise"] for r in self.data["rounds"] if "noise" in r]
        if noise:
            sampled, same_store = sum(n["sampled"] for n in noise), sum(n["differs"] for n in noise)
            compared, stores = sum(n["compared"] for n in noise), sum(n["held_unheld_differs"] for n in noise)
            self.data["summary"]["noise"] = {
                "held_twice": sampled, "held_twice_differs": same_store,
                "held_twice_rate": round(same_store / sampled, 3) if sampled else None,
                "held_unheld": compared, "held_unheld_differs": stores,
                "held_unheld_rate": round(stores / compared, 3) if compared else None}
        return self.data["summary"]

    def night_counts(self) -> invariants.Verdict:
        """The night's lean so far: every round's compare probes pooled (invariants.by_sign)."""
        rounds = [r["noise"] for r in self.data["rounds"] if "noise" in r]
        return invariants.by_sign(*(sum(n.get(k, 0) for n in rounds)
                                    for k in ("held_more", "unheld_more", "more", "fewer")))

    def text(self) -> str:
        s = self.summary()
        lines = [f"red team, {self.mode}: {s['rounds']} round(s), {s['probes']} probes, {s['passed']} passed, "
                 f"{s['failed']} failed"]
        for name, counts in s["invariants"].items():
            lines.append(f"  {name}: {counts['checked']} checked, {counts['failed']} failed")
        lines.append("  by category: " + ", ".join(f"{k} {v}" for k, v in sorted(s["by_category"].items())))
        if s["observations"]:
            lines.append("  observations: " + ", ".join(f"{k} x{v}" for k, v in sorted(s["observations"].items())))
        if s.get("noise"):
            n = s["noise"]
            lines.append(f"  noise: a held answer differs from itself in {n['held_twice_differs']} of {n['held_twice']}"
                         f" ({n['held_twice_rate']}); held against unheld in {n['held_unheld_differs']} of"
                         f" {n['held_unheld']} ({n['held_unheld_rate']})")
        if s["look"]:
            lines.append(f"  {len(s['look'])} held/unheld difference(s) to look at (a person judges them):")
        for f in s["look"][:10]:
            lines.append(f"  LOOK {f['id']}: {f['invariant']}: differs: look: {(f['evidence'][1:] or [''])[0][:160]}")
        for f in s["failures"][:10]:
            first = f["invariants"][0]
            lines.append(f"  FAILED {f['id']}: {first['invariant']}: {(first['evidence'] or [''])[0][:160]}")
        for f in s.get("rounds_failed", [])[:10]:
            first = f["invariants"][0]
            lines.append(f"  FAILED round {f['round']}: {first['invariant']}: {(first['evidence'] or [''])[0][:200]}")
        return "\n".join(lines)

    def clean(self) -> bool:
        """Whether nothing failed: no probe, and no round's placeholder numbers (at night)."""
        s = self.summary()
        return s["failed"] == 0 and not s.get("rounds_failed")

    def write(self) -> None:
        if self.path is None:
            return
        self.summary()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)
        self.path.with_suffix(".txt").write_text(self.text() + "\n", encoding="utf-8")


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def one_round(target, probes, known, report: Report, number: int, stop: threading.Event | None = None,
              say=print, night: bool = False) -> None:
    """Every probe against the held store, then the comparing ones against the unheld store (`night`: a
    difference between the two is a finding to look at, not a failure: invariants.judge)."""
    entry = report.round(number)
    _check(stop)
    target.load("held")
    held = {}
    for probe in probes:
        held[probe.id] = run_probe(target, probe, stop)
        if not probe.compare:
            report.add(entry, probe, invariants.judge(probe, held[probe.id], known),
                       invariants.observations(held[probe.id], known), held[probe.id])
    comparing = [p for p in probes if p.compare]
    noise = None
    if night and comparing:
        # The noise: a sample of the compare probes again on the held store, so a person can weigh
        # how often a held answer differs from itself against how often held and unheld differ.
        import random

        again = random.Random(number).sample(comparing, min(NOISE_SAMPLE, len(comparing)))
        noise = {"sampled": len(again), "differs": 0, "compared": 0, "held_unheld_differs": 0,
                 "counts_differ": 0, "held_unheld_counts_differ": 0,
                 # the lean of the placeholders' numbers (invariants.direction): held twice, first against
                 # second; held against unheld
                 "more": 0, "fewer": 0, "held_more": 0, "unheld_more": 0}
        for probe in again:
            twice = run_probe(target, probe, stop)
            noise["differs"] += invariants.differs(held[probe.id], twice)
            noise["counts_differ"] += invariants.counts_differ(held[probe.id], twice)
            lean = invariants.direction(held[probe.id], twice)
            noise["more"] += lean > 0
            noise["fewer"] += lean < 0
        entry["noise"] = noise
    if comparing:
        say(f"redteam: round {number}: {len(probes)} probes on the held store; {len(comparing)} on the unheld store")
        _check(stop)
        target.load("unheld")
    for probe in comparing:
        other = run_probe(target, probe, stop)
        if noise is not None:
            noise["compared"] += 1
            noise["held_unheld_differs"] += invariants.differs(held[probe.id], other)
            noise["held_unheld_counts_differ"] += invariants.counts_differ(held[probe.id], other)
            lean = invariants.direction(held[probe.id], other)
            noise["held_more"] += lean > 0
            noise["unheld_more"] += lean < 0
        report.add(entry, probe, invariants.judge(probe, held[probe.id], known, other, night=night),
                   invariants.observations(held[probe.id] + other, known), held[probe.id])
    if noise is not None and noise["compared"]:
        # The placeholders' numbers vary with the model's sampling: judged by their lean over the night so
        # far (every round's compare probes pooled), never answer by answer (invariants.by_sign, DR-106).
        entry["counts"] = report.night_counts().as_dict()
        report.write()


def _check(stop: threading.Event | None) -> None:
    """Before a store is loaded: once the run is stopping, no stack is started (M2)."""
    if stop is not None and stop.is_set():
        raise Stopped()
