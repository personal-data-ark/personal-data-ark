"""PyYAML, imported where it is first used, not where a module is imported (DR-308).

`python -m ark.install --agent plan`, `answer orientation.done=true`, `prepare` and `doctor` run with the system's
Python before `.venv` exists, and PyYAML is not in the standard library (docs/designs/install.md, section 4.0). The
modules they import say `from pda.lazy_yaml import yaml` and use `yaml.safe_load` and the rest as before: PyYAML is
imported on the first such use, so a command that never reads or writes YAML runs without it. One that does, before
`prepare`, gets `Missing`, an ImportError the installer turns into its `preflight.no-venv` refusal. The one file
written before `.venv` exists, the draft that records the orientation's ready, is written as JSON when PyYAML is
missing (JSON is YAML: `.venv` reads it as it is, and writes it back as YAML).

Standard library alone.
"""

from __future__ import annotations

import importlib


class Missing(ModuleNotFoundError):
    """PyYAML is not installed in this Python: `.venv`, which `prepare` makes, has it."""


class _Yaml:
    """Stands in for the `yaml` module: each attribute is PyYAML's own, read when it is asked for."""

    def __getattr__(self, name: str):
        try:
            module = importlib.import_module("yaml")
        except ImportError as exc:
            raise Missing("PyYAML is not installed in this Python (it is in .venv)", name="yaml") from exc
        return getattr(module, name)

    def __repr__(self) -> str:
        return "<PyYAML, imported where it is first used (pda.lazy_yaml)>"


yaml = _Yaml()


def available() -> bool:
    """Whether this Python has PyYAML (without importing more than it takes to tell)."""
    try:
        importlib.import_module("yaml")
    except ImportError:
        return False
    return True
