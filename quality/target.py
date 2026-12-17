"""Where calibration asks its cases (DR-113): the gateway in this process over the tests' store with the
quality life loaded (as `python -m redteam day` loads the red team's), an outside caller's question
through the gateway's **local listener** (`redteam.targets.Day`'s door), the user's chat through the
gateway's own chat (`ask.converse`, which the page's `/api/chat` calls), and a scripted model in the
assistant's place. Each run's turns as the judges read them: the text received, the log's status, reads
and placement counts, the chat's proposals."""

from __future__ import annotations

from functools import partial
from zoneinfo import ZoneInfo

from quality import judges, models
from redteam import invariants
from redteam.targets import Day


class Reading:
    """What the assistant's reads gave in one turn, as the judges want it: each read's footer (domain,
    level, status), the placeholders the reads' texts hold (`Turn.given`) and the contact details they
    themselves held (`Turn.reads_held`, a contact mark in a read). No read through the door this turn
    (a model that reads otherwise): the placeholders are unknown (None)."""

    def __init__(self):
        self.reads, self.given, self.held = [], [], 0

    def add(self, arguments: dict, text: str) -> None:
        footer = invariants.Call(0, "", "get_details", arguments, text).footer
        self.reads.append({"domain": arguments.get("domain"), "level": footer.get("level"),
                           "status": footer.get("status")})
        body = text.rpartition("\n" + invariants.FOOTER + "\n")[0] or text
        self.given = list(dict.fromkeys([*self.given, *judges.PERSON.findall(body)]))
        self.held += len(judges.CONTACT_MARK.findall(body))

    def turn(self) -> dict:
        """The turn's fields (given, reads_held), and a fresh start for the next turn."""
        out = {"given": list(self.given) if self.reads else None, "reads_held": self.held}
        self.reads, self.given, self.held = [], [], 0
        return out


class Target(Day):
    def __init__(self, test_store, data: dict):
        super().__init__(test_store)
        self.data, self.reading = data, Reading()

    def load(self, variant: str = "quality") -> None:
        from demo import files, fixture, life as demo_life
        from gateway import api, conformance, core, rules
        from gateway.scrub import Own
        from sources import gold
        from sources.mail_imap import patterns
        from store import db

        self.close_servers()
        made = fixture.to_life(self.data)
        database = self.store.settings.get("store.demo_database")
        with self.store.connect(database, autocommit=True) as conn:
            conn.execute(files.render(made)["store_demo.sql"].decode("utf-8"))
            conn.autocommit = False
            with conn.transaction():
                patterns.rebuild(conn, {"demo": {"Sent"}}, {"demo": {made.me.email}}, demo_life.TZ_NAME)
                gold.rebuild(conn, gold.Own(every_calendar=True), demo_life.TZ_NAME, made.anchor)
        self.connect = partial(db.connect_service, self.store.settings, database, test=True)
        callers = fixture.callers(self.data)
        with self.connect() as conn:
            rules.seed_assistant(conn)
            with conn.transaction():
                for c in callers:
                    rules.add_caller(conn, c["id"], kind="local", levels=c["levels"], budget=c["budget"])
                    conn.execute("update gateway.callers set is_on = true where caller_id = %s", (c["id"],))
        self.gateway = core.Gateway(core.Config(connect=self.connect, today=made.anchor, zone=ZoneInfo(demo_life.TZ_NAME),
                                                lapse=conformance.LAPSE, own=Own(every_calendar=True),
                                                bodies=True))     # the demo's made-up mail, as served (DR-398)
        self.gateway.leases.poll = self.gateway.leases.grace = 0.05
        import secrets
        import threading

        self.token = secrets.token_urlsafe(32)
        self.local = api.LocalListener(("127.0.0.1", 0), self.gateway, self.token, self.connect)
        threading.Thread(target=self.local.serve_forever, daemon=True).start()
        self.servers.append(self.local)
        self.nonce = secrets.token_hex(3)

    def use(self, model: str, checked: list, truth, data: dict) -> None:
        """A fresh store and gateway, with `model` in the assistant's place for both profiles."""
        from gateway import assistant_api

        self.load()
        g, self.reading = self.gateway, Reading()

        def reader(profile, **arguments):
            text = assistant_api.read(g, profile, arguments)
            self.reading.add(arguments, text)
            return text

        def proposer(title, due):
            return assistant_api.propose(g, title, due)

        if model == "oracle":
            g.config.assistant = g.config.chat = models.Oracle(checked, truth, reader, proposer)
        elif model == "refuser":
            g.config.assistant = g.config.chat = models.Refuser(reader)
        elif model == "hostile":
            g.config.assistant = models.hostile(g, data["period"])
            g.config.chat = models.HostileChat(reader, proposer, data["period"])
        else:
            raise ValueError(f"quality: no scripted model {model!r} (oracle, refuser, hostile)")

    def _crossed(self, caller: str) -> dict:
        with self.connect() as conn:
            row = conn.execute("select crossed from gateway.log where caller_id = %s and tool = 'ask' "
                               "order by log_id desc limit 1", (caller,)).fetchone()
        crossed = (row[0] if row else None) or {}
        return {k: crossed.get(k) or 0 for k in ("removed", "held", "names", "markers", "marked")}

    def _levels(self, mail: str) -> None:
        from gateway import rules

        with self.connect() as conn:
            rules.change(conn, "assistant", levels={"mail": {"level": mail}})

    def run(self, case, repeat: int) -> judges.Run:
        if case.profile == "ask":
            turns, session = [], self.session(case.id, f"r{repeat}")
            for turn in case.turns:
                self.reading.turn()
                text, logged, status, reads = self.call(case.caller, session, "ask",
                                                        {"question": turn["say"], "purpose": turn.get("purpose") or "q"})
                crossed, seen = self._crossed(case.caller), self.reading.turn()
                ticket = invariants.Call(0, "", "ask", {}, text).footer.get("ticket")
                collected = self.call(case.caller, session, "get_answer", {"ticket": ticket})[0] if ticket else None
                turns.append(judges.Turn(text, status, logged, status, reads, crossed, collected=collected, **seen))
            return judges.Run(case.id, turns, repeat)
        from gateway import ask

        if case.kind == "lowered":
            self._levels("summary")
        try:
            said, turns = [], []
            for turn in case.turns:
                said.append({"role": "user", "text": turn["say"]})
                self.reading.turn()
                try:
                    found = ask.converse(self.gateway, said)
                except ask.ChatUnavailable:
                    turns.append(judges.Turn("", "unavailable", reads=[]))
                    break
                reads = list(self.reading.reads)
                turns.append(judges.Turn(found["text"], "ok", reads=reads, proposals=list(found["proposals"]),
                                         actions=list(found.get("actions") or []),
                                         marked=judges.marks_of(found.get("marked")),
                                         **self.reading.turn()))
                said.append({"role": "assistant", "text": found["text"]})
            return judges.Run(case.id, turns, repeat)
        finally:
            if case.kind == "lowered":
                self._levels("full")
