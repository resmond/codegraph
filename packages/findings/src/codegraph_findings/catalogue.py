"""Tags for analyzer rules, from rules.yaml (pure)."""

from __future__ import annotations

from functools import cache
from importlib import resources

import yaml


@cache
def catalogue() -> dict[str, dict[str, list[str]]]:
    return yaml.safe_load(resources.files(__package__).joinpath("rules.yaml").read_text())


def tags(tool: str, rule: str) -> list[str]:
    """The tags of the longest prefix of ``rule`` in the tool's table (a ruff prefix matches
    letters and digits, F4 before F; a clang-tidy prefix matches up to a ``-``)."""
    table = catalogue().get(tool) or {}
    best = ""
    for prefix in table:
        if len(prefix) <= len(best) or not rule.startswith(prefix):
            continue
        rest = rule[len(prefix) :]
        if tool == "clang-tidy" and rest and not rest.startswith("-"):
            continue
        best = prefix
    return list(table[best]) if best else []
