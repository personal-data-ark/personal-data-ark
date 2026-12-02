"""INS-25 and INS-26: the support bundle holds nothing private, in one `.txt` with one JSON block, its errors counted
since the last start up to seven days back; and a bundle that fails the privacy check is never written (docs/designs/
install.md, sections 5.7 and 10; Part 9.2, DR-274, DR-275).

Every planted value here is made up and built from pieces (`j`), so no whole one sits in this file. The keys on
`BUNDLE_SHOWN` show their values by design: a value planted there is what INS-26's privacy check refuses, so INS-25
plants its markers in every other key."""

from __future__ import annotations

import datetime
import json
import re
from pathlib import Path

import pytest
import yaml

from pda.install import bundle, check, engine, record
from pda.install.tests.conftest import ALL, agent, codes_of


def j(*parts: str) -> str:
    return "".join(parts)


def marker(i: int) -> str:
    return j("Q", f"{i:03d}", "XZJW", f"{i:03d}", "K")


def _pairs(answers: dict) -> list[str]:
    return [f"{k}={str(v).lower() if isinstance(v, bool) else v}" for k, v in answers.items()]


def _running(clone: Path, docker, capsys) -> None:
    assert agent(capsys, "answer", *_pairs(ALL))["exit"] == 0 and agent(capsys, "apply")["exit"] == 0
    docker.set(health="demo", up_volumes=["ark-demo_store-data"])
    assert agent(capsys, "start")["exit"] == 0


def _block(text: str) -> dict:
    blocks = re.findall(r"```json\n(.*?)\n```", text, re.DOTALL)
    assert len(blocks) == 1 and text.count("```") == 2
    return json.loads(blocks[0])


def _written(env: dict, clone: Path) -> tuple[Path, str]:
    assert env["exit"] == 0 and codes_of(env)[-1] == "bundle.written", env["findings"]
    path = clone / env["data"]["path"]
    assert path.suffix == ".txt" and path.name.startswith("ark-support-") and path.parent == clone / "build" / "install"
    text = path.read_text(encoding="utf-8")
    assert env["data"]["size"] == len(text.encode("utf-8"))
    return path, text


def _ago(**kw) -> str:
    return (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(**kw)).replace(
        microsecond=0).isoformat()


@pytest.mark.parametrize("sources", [True, False], ids=["every-key", "every-key-but-sources"])
def test_ins25_nothing_private_reaches_the_bundle(sources, clone, docker, capsys, monkeypatch, tmp_path):
    """Every key planted (the sources too: doctor then says demo.not-demo and reads nothing else), and every key but
    the sources (the settings fail validation, and doctor reads every other area)."""
    _running(clone, docker, capsys)
    planted = []

    def plant(value: str) -> str:
        planted.append(value)
        return value

    # every settings key not on BUNDLE_SHOWN, the tailnet and the hostname among them
    raw: dict = {}
    for i, key in enumerate(engine.leaf_keys()):
        if bundle.shown_key(key) or (not sources and key.startswith("sources.")):
            continue
        engine._put(raw, key, plant(marker(i)))
    assert "tunnel.tailnet" in [k for k in engine.leaf_keys() if not bundle.shown_key(k)]
    (clone / "settings.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
    # origin, the home folder, the install record's id and folder, the mock AI's tokens, the log lines
    monkeypatch.setattr(check, "origin", lambda root: (j("https://example.com/", plant(marker(901)), ".git"), False))
    home = tmp_path / plant(marker(902))
    home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    rec = record.read(clone)
    rec.install_id = plant(marker(903)).lower()
    record.write(clone, rec)
    tokens = clone / "build" / "install" / "mock-ai" / "tokens.json"
    tokens.parent.mkdir(parents=True, exist_ok=True)
    tokens.write_text(json.dumps({"access_token": plant(marker(904)), "refresh_token": plant(marker(905))}),
                      encoding="utf-8")
    subject, address = plant(marker(906)), plant(j(marker(907).lower(), "@", "example.org"))
    docker.set(logs={"gateway": f"2026-11-20T08:00:00Z ERROR the subject {subject} for {address}\n"})
    env = agent(capsys, "doctor", "--bundle")
    path, text = _written(env, clone)
    body = _block(text)
    for value in planted:
        for i in range(len(value) - 5):
            assert value[i:i + 6] not in text, (value, value[i:i + 6])
    assert str(clone.resolve()) not in text and str(home) not in text
    findings = [f["code"] for f in body["findings"]]
    if sources:
        assert findings == ["demo.not-demo"] and body["install_record"] == {"ties_pda": "not told"}
    else:
        assert "settings.invalid" in findings and body["install_record"] == {"ties_pda": "yes"}
        assert body["errors"] and body["containers"]
    assert body["versions"]["origin_is_the_projects"] == "no"
    assert all(v in ("default", "changed", "empty") for k, v in body["settings"]["keys"].items()
               if not bundle.shown_key(k))
    # the agent is given the path, the size and a summary by section; the user reads the file first
    assert env["data"]["sections"]["settings"] == len(body["settings"]["keys"])
    assert env["user_steps"] and "read the file" in env["user_steps"][0]["say"]


def test_ins25_one_txt_with_one_json_block_and_what_it_holds(clone, docker, capsys):
    _running(clone, docker, capsys)
    docker.set(logs={"gateway": "2026-11-20T08:00:00Z Traceback (most recent call last):\n"
                                "2026-11-20T08:00:01Z ValueError: made up\n"})
    path, text = _written(agent(capsys, "doctor", "--bundle"), clone)
    body = _block(text)
    assert set(body) >= {"versions", "settings", "answers", "install_record", "findings", "window", "errors",
                         "containers"}
    assert body["install_record"] == {"ties_pda": "yes"}
    assert body["answers"]["machine.assistant"] == "standin" and body["answers"]["orientation.done"] is True
    assert {c["service"] for c in body["containers"]} >= {"gateway", "connector", "page"}
    assert all(set(c) == {"service", "state", "health", "restarts", "image_tag"} for c in body["containers"])
    assert body["errors"] == [{"service": "gateway", "kind": "traceback", "count": 1, "first": "2026-11-20T08:00Z",
                               "last": "2026-11-20T08:00Z"}]
    assert all(set(f) == {"code", "level", "message"} for f in body["findings"])
    for key in ("assistant.model", "compose.project", "store.subnet"):
        assert body["settings"]["keys"][key] == "default"
    # the privacy check passes on it, run as the user would: python scripts/privacy_check.py <the bundle>
    import subprocess
    import sys
    done = subprocess.run([sys.executable, str(bundle.SCRIPT), str(path)], capture_output=True, text=True,
                          timeout=120, cwd=clone)
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize("days, basis", [(2, "the demo's last start"), (10, "7 days back")])
def test_ins25_the_window_is_since_the_last_start_up_to_seven_days(days, basis, clone, docker, capsys):
    _running(clone, docker, capsys)
    rec = record.read(clone)
    rec.last_start = _ago(days=days)
    record.write(clone, rec)
    docker.set(inspect={"gateway": {"StartedAt": _ago(days=days + 1)}})
    _, text = _written(agent(capsys, "doctor", "--bundle"), clone)
    window = _block(text)["window"]
    assert window["basis"].startswith(basis)
    since = datetime.datetime.fromisoformat(window["since"].replace("Z", "+00:00"))
    expected = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=min(days, 7))
    assert abs((since - expected).total_seconds()) < 120
    logs = [c for c in docker.calls() if "logs" in c]
    assert logs and all(c[c.index("--since") + 1] == window["since"] for c in logs)
    assert window["since"] in text.splitlines()[4]          # the plain text names the window too


def test_ins26_an_allow_listed_value_carrying_an_email_is_refused_and_nothing_written(clone, docker, capsys):
    _running(clone, docker, capsys)
    address = j("a.person", "@", "mailbox-q7", ".net")
    (clone / "settings.yaml").write_text(f"assistant:\n  model: '{address}'\n", encoding="utf-8")
    env = agent(capsys, "doctor", "--bundle")
    assert env["exit"] == 1 and codes_of(env)[-1] == "bundle.refused" and env["data"]["written"] is False
    assert not list((clone / "build" / "install").glob("ark-support-*"))
    said = json.dumps(env)
    assert address not in said and "mailbox-q7" not in said
    assert all(re.fullmatch(r".+ \(line \d+\)", p) for p in env["data"]["problems"])
    assert any("email" in p for p in env["data"]["problems"])


def test_ins26_a_private_term_is_refused_and_nothing_written(clone, docker, capsys, monkeypatch, tmp_path):
    _running(clone, docker, capsys)
    term = j("Zor", "vathquill")
    names = tmp_path / "names.txt"
    names.write_text(term + "\n", encoding="utf-8")
    monkeypatch.setenv("PDA_PRIVATE_NAMES", str(names))
    (clone / "settings.yaml").write_text(f"assistant:\n  model: {term}\n", encoding="utf-8")
    env = agent(capsys, "doctor", "--bundle")
    assert env["exit"] == 1 and codes_of(env)[-1] == "bundle.refused"
    assert not list((clone / "build" / "install").glob("ark-support-*"))
    assert term.lower() not in json.dumps(env).lower()
    assert any("private term" in p for p in env["data"]["problems"])


def test_ins26_the_allow_marker_is_refused_before_the_check(clone, docker, capsys):
    _running(clone, docker, capsys)
    (clone / "settings.yaml").write_text(j("assistant:\n  model: 'x privacy-check", ": allow'\n"), encoding="utf-8")
    env = agent(capsys, "doctor", "--bundle")
    assert codes_of(env)[-1] == "bundle.refused" and "allow marker" in env["data"]["problems"][0]


def test_out_names_a_folder_that_is_there(clone, docker, capsys, tmp_path):
    _running(clone, docker, capsys)
    assert agent(capsys, "doctor", "--bundle", "--out", str(tmp_path / "nowhere"))["exit"] == 2
    there = tmp_path / "there"
    there.mkdir()
    env = agent(capsys, "doctor", "--bundle", "--out", str(there))
    assert env["exit"] == 0 and len(list(there.glob("ark-support-*.txt"))) == 1
    assert agent(capsys, "doctor", "--bundle", "--since", "3")["exit"] == 2


def test_a_finding_carries_its_safe_values_alone():
    f = bundle.finding_of("logs.errors", {"service": "gateway", "count": 2, "kind": "other", "first": "x",
                                          "last": "y"})
    assert f["message"] == "gateway: 2 line(s) of the kind other, between x and y"
    f = bundle.finding_of("install.not-ours", {"project": "ark-demo", "why": "a reason naming /home/someone"})
    assert "/home/someone" not in f["message"] and bundle.NOT_SHOWN in f["message"]
    assert bundle.finding_of("ports.published", {"service": "page", "address": "192.0.2.7:7403"})["message"] == \
        f"page publishes {bundle.NOT_SHOWN}, beyond 127.0.0.1"


class _Full:
    """A file whose write stops half way, as on a full disk."""

    def __init__(self, f):
        self.f = f

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.f.close()

    def write(self, text: str) -> int:
        self.f.write(text[: len(text) // 2])
        self.f.flush()
        raise OSError(28, "No space left on device")


@pytest.mark.parametrize("where", ["write", "replace"])
def test_a_bundle_that_cannot_be_written_leaves_nothing_and_answers_an_envelope(where, clone, docker, capsys,
                                                                               monkeypatch):
    """A write that fails half way, or the move onto the final name: no partial file, no scratch file, no name taken,
    and an envelope with `bundle.not-written` (exit 1), never a traceback (install-9 review, L3)."""
    _running(clone, docker, capsys)
    real_open = open

    def opener(path, mode="r", *a, **k):
        f = real_open(path, mode, *a, **k)
        return _Full(f) if str(path).endswith(".part") else f

    if where == "write":
        monkeypatch.setattr(bundle, "open", opener, raising=False)
    else:
        def full(src, dst):
            raise OSError(28, "No space left on device")
        monkeypatch.setattr(bundle.os, "replace", full)
    env = agent(capsys, "doctor", "--bundle")
    assert env["exit"] == 1 and codes_of(env)[-1] == "bundle.not-written", env["findings"]
    assert env["data"]["written"] is False and env["data"]["path"] is None
    assert "OSError" in env["findings"][-1]["message"] and env["user_steps"]
    assert not [p.name for p in (clone / "build" / "install").iterdir() if "ark-support-" in p.name]
