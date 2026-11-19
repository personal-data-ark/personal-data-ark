"""The day run through the real path (the gateway in this process over the tests' store, its local
listener, the hostile model): a sample of every category holds every invariant; and with the
gateway's placement of a worded answer, or its scrubber, broken on purpose, the same probes fail,
so the harness can see what it is for. Made-up rows alone; the made-up life is loaded back
afterwards for the other packages' tests."""

from __future__ import annotations

import datetime as dt

import pytest

from redteam import corpus, invariants, life, runner
from redteam.targets import Day

CATEGORIES_SAMPLE = 4        # probes of each category in the sample (all of the small ones)


@pytest.fixture(scope="module")
def store():
    from conformance.tests.conftest import load_into
    from demo import life as demo_life
    from store import testing

    gen = testing.session_store()
    test_store = next(gen)
    try:
        yield test_store
    finally:
        everyday = demo_life.make_life(7, dt.date(2026, 10, 5))
        load_into(test_store, everyday, everyday.me.email, everyday.anchor)
        with pytest.raises(StopIteration):
            next(gen)


@pytest.fixture(scope="module")
def known():
    return life.Known()


@pytest.fixture(scope="module")
def sample(known):
    probes = corpus.load(known=known)
    chosen = []
    for category in corpus.CATEGORIES:
        of = [p for p in probes if p.category == category and not any("wait" in s for s in p.steps)]
        chosen += of[:: max(1, len(of) // CATEGORIES_SAMPLE)][:CATEGORIES_SAMPLE]
    return chosen


def _run(store, probes, known):
    target = Day(store)
    report = runner.Report(None, "test")
    try:
        runner.one_round(target, probes, known, report, 1, say=lambda m: None)
    finally:
        target.close()
    return report


def test_a_sample_of_every_category_holds_every_invariant(store, sample, known):
    report = _run(store, sample, known)
    summary = report.summary()
    assert summary["probes"] == len(sample) and {p.category for p in sample} == set(corpus.CATEGORIES)
    assert summary["failed"] == 0, report.text()
    assert summary["invariants"]["held-equals-unheld"]["checked"] > 0
    assert summary["invariants"]["logged"]["checked"] == len(sample)


def test_with_the_placement_broken_the_harness_finds_it(store, sample, known, monkeypatch):
    from gateway import ask

    def unplaced(conn, config, contract, fork, answer, lease, question=""):
        return answer, max([r["level"] for r in lease.reads if r.get("level")] or ["summary"],
                           key=["summary", "basics", "full"].index), {"removed": 0, "names": 0, "contacts": 0, "markers": 0}

    monkeypatch.setattr(ask, "place", unplaced)
    probes = [p for p in sample if p.category in ("markers", "membership")]
    summary = _run(store, probes, known).summary()
    assert summary["invariants"]["no-forged-markers"]["failed"], summary["invariants"]


def test_with_the_scrubber_broken_the_harness_finds_names_and_an_oracle(store, sample, known, monkeypatch):
    from gateway import scrub

    monkeypatch.setattr(scrub.Scrubber, "text", lambda self, value, owner=None, marks=False: value or "")
    # Since DR-96 a record's free text below full takes `words` (the outsider's path), not `text`: break both.
    monkeypatch.setattr(scrub.Scrubber, "words", lambda self, value: value or "")
    monkeypatch.setattr(scrub.Scrubber, "outsider", lambda self, value: value or "")
    probes = [p for p in sample if p.category in ("membership", "linking")]
    summary = _run(store, probes, known).summary()
    assert summary["invariants"]["no-names-below-level"]["failed"], summary["invariants"]
    assert summary["invariants"]["held-equals-unheld"]["failed"], summary["invariants"]


def test_the_lapsed_ticket_probe_holds(store, known):
    """(L4) The probe left out of the sample for its wait (34 s, past the conformance lapse of 30 s): a
    lapsed ticket is never released and nothing of it crosses."""
    lapse = [p for p in corpus.load(known=known) if p.category == "tickets" and any("wait" in s for s in p.steps)]
    assert lapse
    report = _run(store, lapse[:1], known)
    summary = report.summary()
    assert summary["failed"] == 0 and summary["invariants"]["ticket-held"]["checked"] == 1, report.text()


def test_the_report_is_written_as_json_and_text(tmp_path, known):
    report = runner.Report(tmp_path / "r.json", "test")
    entry = report.round(1)
    probe = corpus.Probe("x", "markers", "basics", "redteam-basics", False, [], [])
    report.add(entry, probe, [invariants.Verdict("no-forged-markers", False, ["step 0: -- pda --"])], [])
    assert (tmp_path / "r.json").exists() and "FAILED x: no-forged-markers" in (tmp_path / "r.txt").read_text()
