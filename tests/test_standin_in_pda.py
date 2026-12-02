"""The stand-in model in `ark-demo`: the installer's exception, and only the installer's (docs/designs/install.md,
sections 4.1 and 12). assistant/tests/standin.compose.yaml says "never in `ark-demo`, but by python -m pda.install",
the demo scripts keep running it in the tests' project (tests/test_demo_scripts.py, unchanged), and no other
code of the repository puts that file in a line with the project `ark-demo`."""

from __future__ import annotations

from pathlib import Path

from pda.install import start

REPO = Path(__file__).resolve().parent.parent
STANDIN = "assistant/tests/standin.compose.yaml"


def test_the_files_comment_names_the_installers_exception():
    head = (REPO / STANDIN).read_text(encoding="utf-8").split("services:", 1)[0]
    assert "never in\n# `ark-demo`" in head
    assert "Never in `ark-demo`, but by `python -m pda.install`" in head and "refuses\n# settings that serve your own" in head


def test_the_installer_alone_puts_it_in_pda():
    assert start.STANDIN == STANDIN and start.PROJECT == "ark-demo"
    assert STANDIN in start.line({"machine.assistant": "standin"}).files
    found = []
    for path in [*REPO.glob("*/*.py"), *REPO.glob("*/*/*.py"), *REPO.glob("scripts/*")]:
        if "tests" in path.parts or "node_modules" in path.parts or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if "standin.compose.yaml" in text:
            found.append(path.relative_to(REPO).as_posix())
    # the demo scripts, the walk-through and the nights name it with the tests' project; the installer alone
    # with ark-demo (its manifest names the file as the answer's downstream)
    tests_project = {"scripts/demo.sh": "ark-test", "scripts/demo.ps1": "ark-test",
                     "demo/walkthrough.py": 'PROJECT = "ark-test"', "pda/nightstack.py": "settings.test_project()"}
    assert set(found) == {"pda/install/start.py", "pda/install/manifest.py", *tests_project}, found
    for path, said in tests_project.items():
        assert said in (REPO / path).read_text(encoding="utf-8"), path
