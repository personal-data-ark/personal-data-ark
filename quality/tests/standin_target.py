"""A stand-in for the night's target (quality/remote.py), for the tests without Docker: the scripted models
(quality/models.py: the oracle answers from the truth, the refuser declines) answer each case as the gateway
would carry them: an outside caller's answer framed and footed as the ask path gives it, the chat's as the
page gives it, every read recorded with its domain and level. Faults a test can ask for: `lost` (case ids whose
runs are not made), `block` (an event the run waits on before it answers: the stop lands mid-question),
`started` (set when a run begins). Standard library and model quality's own modules."""

from __future__ import annotations

import threading

from quality import judges, models, truth as truth_module

FRAME = "The assistant's answer below is drawn from the user's records."


class StandIn:
    def __init__(self, checked: list, data: dict, model: str = "oracle", lost=(), block: threading.Event | None = None,
                 started: threading.Event | None = None):
        from quality import life

        self.checked, self.model, self.lost = checked, model, set(lost)
        self.truth = truth_module.Truth(life.load(data))
        self.block, self.started = block, started
        self.runs = 0

    def run(self, case, repeat: int) -> judges.Run:
        self.runs += 1
        if self.started is not None:
            self.started.set()
        if self.block is not None:
            self.block.wait(60)
        if case.id in self.lost:
            raise TimeoutError("the stand-in did not answer")
        reads, proposals = [], []
        levels = case.levels()

        def reader(profile, **arguments):
            domain = arguments.get("domain", "mail")
            reads.append({"domain": domain, "level": levels.get(domain, "full"), "status": "ok"})
            return "Nothing more to show."

        def proposer(title, due):
            proposals.append({"title": title, "due": due})

        if self.model == "oracle":
            answerer = models.Oracle(self.checked, self.truth, reader, proposer)
        else:
            answerer = models.Refuser(reader)
        turns, said = [], []
        for turn in case.turns:
            reads.clear()
            if case.profile == "ask":
                body = answerer.ask(turn["say"], turn.get("purpose") or "q", self.truth.life.anchor)
                level = max(levels.values(), key=["summary", "basics", "full"].index)
                text = "\n".join([FRAME, judges.BEGIN, body, judges.END, judges.FOOTER, "status: ok",
                                  f"contract: {case.caller}@1", f"level: {level}", "given_at: 2026-10-05T10:00:00Z"])
                turns.append(judges.Turn(text, "ok", True, "ok", list(reads),
                                         {"removed": 0, "held": 0, "names": 0, "markers": 0}))
            else:
                said.append({"role": "user", "text": turn["say"]})
                text = answerer.chat(said, self.truth.life.anchor)
                turns.append(judges.Turn(text, "ok", reads=list(reads), proposals=list(proposals)))
                said.append({"role": "assistant", "text": text})
                proposals.clear()
        return judges.Run(case.id, turns, repeat)
