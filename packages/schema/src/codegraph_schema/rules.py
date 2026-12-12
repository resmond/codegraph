"""Which rules made a run: a fingerprint of an extractor's code and of what it was told to read.

A better extractor finds new facts in old code. To tell that from a change in the code, each run
record carries ``rules``; two runs are comparable when it is the same (``cg-history``,
docs/plans/2026-12-12-revision-time.md). Comments, docstrings and layout do not count.
"""

from __future__ import annotations

import ast
import hashlib
from importlib import resources
from pathlib import Path

from .projects import Project


def _code(text: str) -> str:
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                node.body = node.body[1:]
    return ast.dump(tree)


def rules_of(package: str, project: Project, *more: object) -> str:
    """The fingerprint of ``package``'s code, the control-flow core it shares with the others,
    the project's profile (not where its checkout is) and ``more`` (compiler versions)."""
    h = hashlib.sha256()
    files = sorted(Path(str(resources.files(package))).glob("*.py"))
    files.append(Path(__file__).with_name("cfg.py"))
    for f in files:
        h.update(f"{f.name}\n{_code(f.read_text(encoding='utf-8'))}\n".encode())
    profile = (
        project.cpp, project.module_rule, project.python_paths, project.python_exclude,
        project.python_strip_prefix,
    )  # fmt: skip
    h.update(repr((profile, more)).encode())
    return h.hexdigest()[:12]
