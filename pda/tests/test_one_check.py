"""One shared check for every command that touches the live Ark (round 5, attacker L1 and the operator's rule;
DR-130). Every subcommand of every Ark command that has subcommands is walked from its own parser: each is
either refused from a checkout while a release copy is in use, or on pda.release's explicit, reasoned list of
the allowed. An exemption is named by command and flag in that list, never inferred from an argument some
other command happens to have. Nothing here runs past the check: a stand-in for it stops every command it
lets through, and no docker is ever called."""

from __future__ import annotations

import argparse
import importlib
import subprocess
from pathlib import Path

import pytest

from pda import release

REPO = Path(__file__).resolve().parent.parent.parent
# The command's name in pda.release's list, and the module whose main() parses it.
MAINS = {
    "action_agent": "action_agent.__main__", "assistant": "assistant.__main__", "connector": "connector.__main__",
    "demo": "demo.__main__", "gateway": "gateway.__main__", "pda.release": "pda.release", "pda.gpu": "pda.gpu",
    "pda.settings": "pda.settings", "push": "push.__main__", "quality": "quality.__main__",
    "redteam": "redteam.__main__", "sources": "sources.__main__", "store": "store.__main__", "web": "web.__main__",
    "ark.install": "pda.install.__main__",
}


class _Stop(BaseException):
    """Raised in place of going on: nothing past the parser, or past a check that let a command through."""


def _parser(module: str, monkeypatch) -> argparse.ArgumentParser:
    found = {}

    def capture(self, args=None, namespace=None):
        found["parser"] = self
        raise _Stop

    with monkeypatch.context() as m:
        m.setattr(argparse.ArgumentParser, "parse_args", capture)
        with pytest.raises(_Stop):
            importlib.import_module(MAINS[module]).main([])
    return found["parser"]


def _subcommands(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    return next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction)).choices


def _argv(name: str, sub: argparse.ArgumentParser) -> list[str]:
    """The subcommand with made-up values for what it requires."""
    argv = [name]
    for action in sub._actions:
        if not action.option_strings and action.dest != "help":
            argv += ["made-up"] * (action.nargs if isinstance(action.nargs, int) else 1) if action.nargs != "?" else []
        elif action.required:
            argv += [action.option_strings[0], "made-up"]
    return argv


def test_every_main_with_subcommands_is_walked():
    """A new `__main__` with subcommands is listed here and in pda.release, or this fails."""
    found = set()
    for path in REPO.glob("*/__main__.py"):
        if "add_subparsers" in path.read_text(encoding="utf-8"):
            found.add(path.parent.name)
    for path in (REPO / "pda").glob("*.py"):
        if "add_subparsers" in path.read_text(encoding="utf-8"):
            found.add(f"pda.{path.stem}")
    for path in (REPO / "pda").glob("*/__main__.py"):          # a package's own command, under ark.'s name (DR-362)
        if "add_subparsers" in path.read_text(encoding="utf-8"):
            name = path.parent.name
            found.add(f"ark.{name}" if (REPO / "ark" / name / "__main__.py").is_file() else f"pda.{name}")
    assert found == set(MAINS), found ^ set(MAINS)
    assert set(release.COMMANDS) == set(MAINS) | {"pda.upgrade"}


@pytest.mark.parametrize("module", sorted(MAINS))
def test_each_subcommand_is_on_the_list_live_or_allowed_with_a_reason(module, monkeypatch):
    names = set(_subcommands(_parser(module, monkeypatch)))
    assert names == set(release.COMMANDS[module]), (module, names ^ set(release.COMMANDS[module]))
    for name, rule in release.COMMANDS[module].items():
        assert len(rule.why) > 20, (module, name, "a reason, said")
        assert not rule.unless or rule.live, (module, name, "an exemption only of a live command")


def test_the_containers_own_commands_are_allowed_ones():
    """demo generate and sources fake-imap run in containers that mount their own package alone, so their
    mains skip the check for them by name: the list must allow them."""
    from demo import __main__ as demo_main
    from sources import __main__ as sources_main

    for module, names in (("demo", demo_main.CONTAINER_ONLY), ("sources", sources_main.CONTAINER_ONLY)):
        for name in names:
            assert not release.COMMANDS[module][name].live, (module, name)


def _copy(tmp_path: Path) -> Path:
    copy = tmp_path / "ark-live"
    copy.mkdir()
    for args in (["init", "-q"], ["config", "--local", release.MARK, "true"]):
        subprocess.run(["git", "-c", "core.hooksPath=", *args], cwd=copy, check=True, capture_output=True)
    return copy


LIVE = [(module, name) for module, rules in sorted(release.COMMANDS.items()) for name, rule in sorted(rules.items())
        if rule.live and module in MAINS]


@pytest.mark.parametrize("module,name", LIVE)
def test_each_live_subcommand_is_refused_from_a_checkout_while_a_copy_is_in_use(module, name, tmp_path, monkeypatch,
                                                                                 capsys):
    """Through the module's own main(): the check is asked with this very subcommand, it refuses, and the
    command stops there (non-zero) with no docker or git of its own run."""
    monkeypatch.setenv(release.DIR_VARIABLE, str(_copy(tmp_path)))
    sub = _subcommands(_parser(module, monkeypatch))[name]
    asked = []
    real = release.gate

    def spy(mod, command, args=None, **kw):
        said = real(mod, command, args, **kw)
        asked.append((mod, command, said))
        if said is None:
            raise _Stop                     # let through: never run it here
        return said

    monkeypatch.setattr(release, "gate", spy)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail(f"ran {a[0] if a else k}"))
    if module == "action_agent":
        from action_agent import __main__ as agent

        monkeypatch.setattr(agent, "_host", lambda args: pytest.fail("the host side started"))
    code = importlib.import_module(MAINS[module]).main(_argv(name, sub))
    said = capsys.readouterr()
    assert code not in (0, None), (module, name, code)
    assert [(m, c) for m, c, _ in asked] == [(module, name)], asked
    assert asked[0][2] and "refused" in asked[0][2] and "refused" in said.out + said.err


def test_an_exemption_is_named_by_command_and_flag_never_inferred():
    """Round 5, attacker L1: `seed FOLDER` got past the check because any command with an argument named
    `folder` was let through. Now each exemption is the list's, for its own command alone."""
    ns = argparse.Namespace
    assert release.COMMANDS["action_agent"]["seed"].unless == {"config": True}
    assert release.COMMANDS["action_agent"]["secure-secrets"].unless == {"folder": True}
    assert release.COMMANDS["pda.settings"]["env"].unless == {"test": True, "write": False}
    exempt = {name: rule.unless for rules in release.COMMANDS.values() for name, rule in rules.items() if rule.unless}
    assert all(set(flags) <= {"config", "folder", "test", "write"} for flags in exempt.values()), exempt
    # the flags themselves, with a copy in use (gate's refusal stands unless the exact flags are given)
    rule = release.COMMANDS["pda.settings"]["env"]
    given = lambda **kw: all(bool(kw.get(n)) == w for n, w in rule.unless.items())  # noqa: E731
    assert given(test=True) and not given(test=True, write=True) and not given(write=True) and not given()
    assert release.gate("nowhere", "made-up") and "not in pda.release's list" in release.gate("nowhere", "made-up")
    assert release.gate("action_agent", "boot-iso", ns()) is None


def test_the_probes_seed_is_refused_and_writes_nothing(tmp_path, monkeypatch, capsys):
    """wsr5 attacker probe_seed_gate: `main(['seed', dir])` returned 0 from a checkout while a copy was in use."""
    from action_agent import __main__ as agent
    from action_agent import seed

    monkeypatch.setenv(release.DIR_VARIABLE, str(_copy(tmp_path)))
    monkeypatch.setattr(seed, "write", lambda *a, **k: pytest.fail("a seed was written"))
    out = tmp_path / "seed-out"
    assert agent.main(["seed", str(out)]) == 2 and "seed: refused" in capsys.readouterr().out
    assert not out.exists()
    assert agent.where_problem("seed", args=argparse.Namespace(command="seed", folder=str(out), config="x")) is None, \
        "the elevated build's own (--config), named in the list"


def test_the_upgrade_asks_the_check_too(monkeypatch):
    asked = []

    def spy(mod, command, args=None, **kw):
        asked.append((mod, command))
        raise _Stop

    monkeypatch.setattr(release, "gate", spy)
    from pda import upgrade

    with pytest.raises(_Stop):
        upgrade.main(["v0.0.0", "--dry-run"])
    assert asked == [("pda.upgrade", "upgrade")]
