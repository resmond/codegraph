"""Proposal kind ``missing-override``: a method that overrides a base method (OVERRIDES edge) but
whose declaration has neither ``override`` nor ``final``.

Why it is worth doing: with ``override`` the compiler rejects the method if the base signature
changes, instead of silently creating a new, never-called virtual. Applied by clang-tidy
``modernize-use-override``; verified by a build.

Every known location of the method (codegraph's ``locs``) is classified as an in-class
declaration, an out-of-class definition (``Owner::name(``; ``override`` is not allowed there)
or a macro invocation. Only an in-class declaration is judged. Skipped, with a reason (pure
rules, unit-tested):
  already-marked   the in-class declaration already says override or final
  macro-generated  no in-class declaration, but a macro invocation declares the method
                   (PROPERTY_HEADER_WITH_OVERRIDE, DEF_STD_CMD_A, ...): the macro decides, and
                   changing it is a different, wider change (it affects every user)
  no-declaration   only an out-of-class definition is known
  outside-module   the in-class declaration is not in the module being piloted
  no-source        the declaration text could not be read
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from codegraph_annotations.model import proposal_id, snippet_sha

KIND = "missing-override"
HEADER_SUFFIXES = (".h", ".hh", ".hpp", ".hxx")
_MACRO_LINE = re.compile(r"^\s*[A-Z][A-Z0-9_]*\s*(\(|;|$)")
_MARKED = re.compile(r"\b(override|final)\b")
EVIDENCE = (
    "MATCH (f:Function {project: 'freecad', usr: $key})-[:OVERRIDES]->(b) "
    "RETURN f.qname AS method, f.locs AS declared_at, b.qname AS overrides, b.file AS base_file"
)


@dataclass(frozen=True)
class Candidate:
    usr: str
    qname: str
    kind: str
    file: str  # location codegraph chose (definition if any)
    line: int
    locs: tuple[str, ...]  # every distinct file:line
    base: str  # one overridden method's qname
    base_file: str | None


def sites(c: Candidate) -> list[tuple[str, int]]:
    """Every distinct known location, headers first."""
    found = {(f, int(n)) for f, n in (loc.rsplit(":", 1) for loc in c.locs or ())}
    found.add((c.file, c.line))
    return sorted(found, key=lambda s: (not s[0].endswith(HEADER_SUFFIXES), s))


def classify(line_text: str, name: str, statement: str | None = None) -> str:
    """'macro', 'definition' (out of class: Owner::name( or an explicit template<>
    specialisation) or 'declaration' (in class). ``statement`` is the whole declaration (it
    may continue on the next lines); the macro test looks at the first line only."""
    if _MACRO_LINE.match(line_text):
        return "macro"
    stmt = statement if statement is not None else line_text
    if re.match(r"\s*template\s*<\s*>", stmt):
        return "definition"
    line_text = stmt
    if re.search(rf"\b\w+\s*::\s*~?{re.escape(name.lstrip('~'))}\s*\(", line_text):
        return "definition"
    return "declaration"


def declaration_text(lines: list[str], line: int, max_lines: int = 8) -> str:
    """The declaration starting at ``line`` (1-based) up to its ';' or '{'."""
    text = " ".join(lines[line - 1 : line - 1 + max_lines])
    end = min((i for i in (text.find(";"), text.find("{")) if i >= 0), default=len(text))
    return text[:end]


def judge(
    c: Candidate, read: Callable[[str], str | None], module_prefix: str
) -> tuple[str, dict | None]:
    """('propose', proposal data) or (skip reason, None)."""
    name = c.qname.rsplit("::", 1)[-1]
    kinds: dict[str, list[tuple[str, int, list[str]]]] = {}
    for file, line in sites(c):
        text = read(file)
        lines = text.splitlines() if text is not None else []
        if not 0 < line <= len(lines):
            continue
        kind = classify(lines[line - 1], name, declaration_text(lines, line))
        kinds.setdefault(kind, []).append((file, line, lines))
    if not kinds:
        return "no-source", None
    if "declaration" not in kinds:
        return ("macro-generated" if "macro" in kinds else "no-declaration"), None
    file, line, lines = kinds["declaration"][0]
    if not file.startswith(module_prefix):
        return "outside-module", None
    decl = declaration_text(lines, line)
    if _MARKED.search(decl):
        return "already-marked", None
    base = f"`{c.base}`" + (f" ({c.base_file})" if c.base_file else "")
    return "propose", {
        "id": proposal_id(KIND, c.usr),
        "kind": "refactor-proposal",
        "proposal": KIND,
        "key": c.usr,
        "symbol": c.qname,
        "anchor": {"file": file, "line": line, "snippet_sha": snippet_sha(decl)},
        "declaration": " ".join(decl.split()),
        "rationale": (
            f"`{c.qname}` overrides {base} but its declaration has no `override`/`final`. "
            f"Marking it lets the compiler reject `{name}` if the base signature changes, "
            "instead of silently adding a new virtual that is never called."
        ),
        "change": {
            "tool": "clang-tidy",
            "check": "modernize-use-override",
            "file": file,
            "line": line,
            "edit": "add `override` before the ';' or '{' of the declaration",
        },
        "evidence_query": EVIDENCE,
        "status": "proposed",
        "reviewer": None,
        "review_note": None,
    }
