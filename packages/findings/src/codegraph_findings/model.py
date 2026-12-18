"""One finding, whatever the analyzer, and its fingerprint (pure; no Neo4j, no subprocess).

The fingerprint is what makes a finding the same finding on another night: the tool, the rule,
the file, the text of the line (stripped) and which of the equal ones it is in the file. It does
not use the line number, so a finding keeps its identity when code above it moves (SARIF's
``partialFingerprints``; SonarQube's line hash does the same).
"""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field, replace


@dataclass(frozen=True)
class Finding:
    tool: str  # ruff | clang-tidy
    rule: str  # F401, bugprone-macro-parentheses, ...
    file: str  # relative to the checkout
    line: int
    col: int = 0
    end: int = 0  # last line; 0: same as line
    level: str = "warning"  # SARIF level: error | warning | note
    message: str = ""
    also: tuple[str, ...] = ()  # other names of the same check (clang-tidy aliases)
    text: str = ""  # the source line, stripped: part of the fingerprint
    fingerprint: str = field(default="", compare=False)

    @property
    def last(self) -> int:
        return self.end or self.line


def fingerprint(f: Finding, nth: int) -> str:
    key = "\x1f".join((f.tool, f.rule, f.file, " ".join(f.text.split()), str(nth)))
    return hashlib.sha1(key.encode()).hexdigest()[:20]


def with_fingerprints(findings: Iterable[Finding]) -> list[Finding]:
    """Give each finding its fingerprint; equal ones in a file are told apart by their order."""
    out, seen = [], Counter()
    for f in sorted(findings, key=lambda f: (f.file, f.line, f.col, f.tool, f.rule)):
        k = (f.tool, f.rule, f.file, " ".join(f.text.split()))
        out.append(replace(f, fingerprint=fingerprint(f, seen[k])))
        seen[k] += 1
    return out


def attach_text(findings: Iterable[Finding], read_line) -> list[Finding]:
    """Fill ``text`` from the source: ``read_line(file, line)`` returns the line or ''."""
    return [f if f.text else replace(f, text=read_line(f.file, f.line).strip()) for f in findings]


class LineReader:
    """Lines of the checkout's files, each file read once."""

    def __init__(self, root) -> None:
        self.root = root
        self._files: dict[str, list[str]] = {}

    def __call__(self, rel: str, line: int) -> str:
        if rel not in self._files:
            try:
                self._files[rel] = (self.root / rel).read_text(errors="replace").splitlines()
            except OSError:
                self._files[rel] = []
        lines = self._files[rel]
        return lines[line - 1] if 0 < line <= len(lines) else ""
