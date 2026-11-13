"""The suite imports nothing of the implementation: any build can be tested with it. Its own
modules (conformance/*.py, not its tests) may import the standard library, the MCP SDK's client and
what that SDK brings (httpx, anyio), and each other; nothing of the gateway, the connector, the
shared code, the store, the demo or any other part of this repository."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

SUITE = Path(__file__).resolve().parents[1]
ALLOWED = {"mcp", "httpx", "anyio", "conformance"}
REPOSITORY_PARTS = {"gateway", "connector", "pda", "store", "demo", "sources", "web", "push", "assistant",
                    "action_agent", "scripts", "tests"}


def imported(path: Path) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                found.add("conformance")
            elif node.module:
                found.add(node.module.split(".")[0])
        elif isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) in (
                "__import__", "import_module"):
            found.add("<dynamic>")
    return found


def test_the_suite_imports_the_standard_library_and_the_mcp_client_alone():
    modules = sorted(SUITE.glob("*.py"))
    assert {m.name for m in modules} >= {"__main__.py", "checks.py", "wire.py"}
    for module in modules:
        names = imported(module)
        assert not names & REPOSITORY_PARTS, f"{module.name} imports {sorted(names & REPOSITORY_PARTS)}"
        others = {n for n in names - ALLOWED if n not in sys.stdlib_module_names}
        assert not others, f"{module.name} imports {sorted(others)}"


def test_the_check_sees_a_forbidden_import(tmp_path):
    planted = tmp_path / "planted.py"
    planted.write_text("from gateway import core\nimport importlib\nimportlib.import_module('x')\n", encoding="utf-8")
    assert {"gateway", "<dynamic>"} <= imported(planted)
