"""The suite imports nothing of the implementation: any build can be tested with it. Its own
modules (every .py of the conformance package but its tests) may import the standard library, the
MCP SDK's client and what that SDK brings (httpx, anyio), and each other; nothing of the gateway,
the connector, the shared code, the store, the demo or any other part of this repository. Two
checks: every import and every way round one read from the source (exec, eval, compile,
`__import__`, importlib and its helpers by any spelling, runpy, a change to `sys.path`), and the
modules a fresh interpreter holds after importing the suite as `python -m conformance` would."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

SUITE = Path(__file__).resolve().parents[1]
REPO = SUITE.parent
ALLOWED = {"mcp", "httpx", "anyio", "conformance"}
REPOSITORY_PARTS = {"gateway", "connector", "pda", "store", "demo", "sources", "web", "push", "assistant",
                    "action_agent", "scripts", "tests", "deploy"}
# Standard-library ways to load code by name or path: a module of the suite needs none of them.
LOADERS = {"importlib", "runpy", "imp", "pkgutil", "zipimport", "code", "codeop", "builtins"}
BY_NAME = {"__import__", "import_module", "spec_from_file_location", "module_from_spec", "run_module", "run_path",
           "find_spec", "load_module", "exec_module"}
CALLS = BY_NAME | {"exec", "eval", "compile"}


def imported(path: Path) -> set[str]:
    """The top-level names a module imports, with "<dynamic>" for any way round an import statement."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                found.add("conformance")
            elif node.module:
                found.add(node.module.split(".")[0])
        elif isinstance(node, ast.Name) and node.id in CALLS:
            found.add("<dynamic>")
        elif isinstance(node, ast.Attribute) and (
                (node.attr in CALLS and not (node.attr == "compile" and getattr(node.value, "id", None) == "re"))
                or (node.attr in ("path", "meta_path", "modules") and getattr(node.value, "id", None) == "sys")):
            found.add("<dynamic>")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in BY_NAME:
            found.add("<dynamic>")          # getattr(module, "import_module") and its like
    if found & LOADERS:
        found.add("<dynamic>")
    return found


def suite_modules() -> list[Path]:
    return sorted(p for p in SUITE.rglob("*.py") if "tests" not in p.relative_to(SUITE).parts)


def test_the_suite_imports_the_standard_library_and_the_mcp_client_alone():
    modules = suite_modules()
    assert {m.name for m in modules} >= {"__main__.py", "checks.py", "wire.py"}
    for module in modules:
        names = imported(module)
        assert "<dynamic>" not in names, f"{module.name} loads code by a way round an import statement"
        assert not names & REPOSITORY_PARTS, f"{module.name} imports {sorted(names & REPOSITORY_PARTS)}"
        others = {n for n in names - ALLOWED if n not in sys.stdlib_module_names}
        assert not others, f"{module.name} imports {sorted(others)}"


def test_the_check_sees_a_forbidden_import_by_every_spelling(tmp_path):
    cases = {
        "plain": "from gateway import core\n",
        "import_module": "import importlib\nimportlib.import_module('x')\n",
        "exec": "exec('from gateway import core')\n",
        "getattr": "import importlib\ngetattr(importlib, 'import_module')('gateway.core')\n",
        "runpy": "import runpy\nrunpy.run_module('gateway.rules')\n",
        "spec": "import importlib.util as u\nu.spec_from_file_location('g', 'gateway/core.py')\n",
        "sys_path": "import sys\nsys.path.append('..')\n",
        "builtin": "__import__('gateway')\n",
    }
    for name, source in cases.items():
        planted = tmp_path / f"{name}.py"
        planted.write_text(source, encoding="utf-8")
        found = imported(planted)
        assert found & ({"<dynamic>"} | REPOSITORY_PARTS), name


def test_importing_the_suite_pulls_in_nothing_of_the_repository():
    probe = (
        "import json, sys\n"
        "before = set(sys.modules)\n"
        "import conformance.__main__, conformance.checks, conformance.wire, conformance.reference\n"
        f"parts = {sorted(REPOSITORY_PARTS)!r}\n"
        "print(json.dumps(sorted(m for m in set(sys.modules) - before if m.split('.')[0] in parts)))\n")
    done = subprocess.run([sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {str(REPO)!r})\n" + probe],
                          capture_output=True, text=True, timeout=120, cwd=str(SUITE.parent))
    assert done.returncode == 0, done.stderr[-500:]
    assert json.loads(done.stdout.strip().splitlines()[-1]) == []
