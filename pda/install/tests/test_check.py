"""INS-9, its check's half: `check` shows a hand edit without blocking it, and blocks only an invalid one
(docs/designs/install.md, section 10). `adopt` and `restore`, the two fixes it names, are Part 8.1's: they are
named, and refuse as not built until then."""

from __future__ import annotations

import pytest

from pda.install.tests.conftest import ALL, agent, codes_of

MODEL = {**ALL, "machine.assistant": "model", "assistant.small_gpu": True}
MARKER = "Zq8Wv3Lp7Mk2Xr9T"        # a made-up store password, valid for pda.settings


def _applied(capsys, answers=MODEL):
    pairs = [f"{k}={str(v).lower() if isinstance(v, bool) else v}" for k, v in answers.items()]
    assert agent(capsys, "answer", *pairs)["exit"] == 0
    assert agent(capsys, "apply")["exit"] == 0


def test_after_apply_with_every_answer_given_check_passes(clone, capsys):
    _applied(capsys)
    done = agent(capsys, "check")
    assert done["exit"] == 0 and done["ok"], done
    assert "files.hand-edit" not in codes_of(done)


def test_before_apply_check_says_what_is_not_done(clone, capsys):
    done = agent(capsys, "check")
    assert done["exit"] == 1 and "questions.unanswered" in codes_of(done) and "files.not-applied" in codes_of(done)


EDITS = {
    "value": (lambda t: t.replace("small_gpu: true", "small_gpu: false"), ["assistant.small_gpu"]),
    "key": (lambda t: t + "page:\n  today: 2026-10-05\n", ["page.today"]),
    "comment": (lambda t: t + "# a note of mine\n", []),
}


@pytest.mark.parametrize("edit", sorted(EDITS))
def test_a_hand_edit_warns_names_its_keys_and_lines_and_does_not_block(edit, clone, capsys):
    _applied(capsys)
    path = clone / "settings.yaml"
    change, keys = EDITS[edit]
    path.write_bytes(change(path.read_text(encoding="utf-8")).encode("utf-8"))
    edited = path.read_bytes()
    done = agent(capsys, "check")
    hand = [f for f in done["findings"] if f["code"] == "files.hand-edit"]
    assert len(hand) == 1 and hand[0]["level"] == "warn"
    assert "adopt" in hand[0]["fix"]["say"] and "restore" in hand[0]["fix"]["say"]
    assert [k["key"] for k in done["data"]["difference"]["keys"]] == keys
    assert done["data"]["difference"]["lines"]["added"], done["data"]["difference"]
    # never blocking: no finding fails; deploy/ behind the edit is "not done yet" (apply writes it), else exit 0
    assert done["ok"] and set(codes_of(done)) & {"settings.invalid", "files.env-stale"} == set()
    behind = [f["message"] for f in done["findings"] if f["code"] == "files.not-applied"]
    assert done["exit"] == (1 if behind else 0) and all("deploy/" in m for m in behind)
    assert (edit == "comment") == (not behind)
    # apply leaves the edited file as it is, and writes the other files from it
    applied = agent(capsys, "apply")
    assert {f["path"]: f["state"] for f in applied["data"]["files"]}["settings.yaml"] == "left: a hand edit"
    assert path.read_bytes() == edited
    assert agent(capsys, "check")["exit"] == 0
    # its two fixes are Part 8.1's: named, refused until built
    for fix in ("adopt", "restore"):
        refused = agent(capsys, fix)
        assert refused["exit"] == 2 and codes_of(refused) == ["refused.not-built"]
        assert "Part 8.1" in refused["findings"][0]["message"]


def test_a_changed_password_is_shown_as_changed_never_its_value(clone, capsys):
    _applied(capsys)
    path = clone / "settings.yaml"
    roles = "".join(f"    {r}:\n      password: {MARKER}{i}\n"
                    for i, r in enumerate(("sources", "page", "gateway", "page_dev")))
    path.write_text(path.read_text(encoding="utf-8") + f"store:\n  password: {MARKER}\n  roles:\n{roles}",
                    encoding="utf-8")
    done = agent(capsys, "check")
    key = next(k for k in done["data"]["difference"]["keys"] if k["key"] == "store.password")
    assert key["now"] == "changed" and done["ok"], done["findings"]
    for argv in (["check"], ["apply"], ["plan"], ["questions"], ["start", "--dry-run"]):
        env = agent(capsys, *argv)
        assert MARKER not in str(env) and MARKER[:6] not in str(env), argv


@pytest.mark.parametrize("bad", ["unknown: 1\n", "gateway:\n  mode: own\npage:\n  mode: own\n"],
                         ids=["fails-validation", "fails-demo-only"])
def test_an_edit_that_fails_validation_or_the_made_up_life_fails_check_and_apply_and_start_refuse(bad, clone,
                                                                                                capsys):
    _applied(capsys)
    path = clone / "settings.yaml"
    path.write_text(path.read_text(encoding="utf-8") + bad, encoding="utf-8")
    done = agent(capsys, "check")
    assert done["exit"] == 1 and not done["ok"]
    assert codes_of(done)[-1] in ("settings.invalid", "demo.not-demo") or \
        {"settings.invalid", "demo.not-demo"} & set(codes_of(done))
    for argv in (["apply"], ["start"], ["start", "--dry-run"]):
        refused = agent(capsys, *argv)
        assert refused["exit"] == 2, (argv, refused)
        assert {"settings.invalid", "demo.not-demo"} & set(codes_of(refused)), argv


def test_an_edited_env_fails_naming_the_file(clone, capsys):
    _applied(capsys)
    env = clone / "deploy" / ".env"
    env.write_text(env.read_text(encoding="utf-8") + "PDA_EXTRA=1\n", encoding="utf-8")
    done = agent(capsys, "check")
    stale = [f for f in done["findings"] if f["code"] == "files.env-stale"]
    assert done["exit"] == 1 and [f["message"] for f in stale] == [
        "deploy/.env is not what env --write would write now"]
    assert agent(capsys, "apply")["exit"] == 0 and agent(capsys, "check")["exit"] == 0
