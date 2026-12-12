"""Where code creates document objects by type: `doc.addObject("Part::Box")` (text in, facts out).

FreeCAD creates objects by the name of their type, so no call graph shows it. The name is read
where it is written out:

  literal   Python `x.addObject("T", ...)`, C++ `doc->addObject("T")`
  template  C++ `doc->addObject<T>(...)`
  command   Python source inside a string: C++ `doCommand(Doc, "...addObject('T')")` or a raw
            string, Python `Gui.doCommand("...")`, also when the string is built in a variable
            first. Whether the string is ever run is not checked

A name held in a variable or put in by a format (`addObject('%s')`) is not seen.
"""

from __future__ import annotations

import ast
import re
import warnings
from bisect import bisect_right
from collections.abc import Iterator
from dataclasses import dataclass

METHODS = ("addObject", "newObject", "newObjectAt")

_METHOD = "|".join(METHODS)
_TYPE = r"[A-Za-z_]\w*(?:::[A-Za-z_]\w*)+"
_COMMAND = re.compile(rf"\b(?:{_METHOD})\s*\(\s*(?P<q>\\?[\"'])(?P<type>{_TYPE})(?P=q)")
_LITERAL = re.compile(rf'\b(?:{_METHOD})\s*\(\s*"(?P<type>{_TYPE})"')
_TEMPLATE = re.compile(r"\b(?:addObject)\s*<\s*(?P<type>[A-Za-z_][\w:]*)\s*>\s*\(")
# comments, or what may hold something that looks like one
_CPP_TOKEN = re.compile(
    r'''(?P<comment>//[^\n]*|/\*.*?\*/)|R"(?P<d>[^\s()\\]{0,16})\(.*?\)(?P=d)"'''
    r"""|"(?:[^"\\\n]|\\.)*"|(?<![0-9a-fA-F])'(?:[^'\\\n]|\\.)+[']""",
    re.S,
)


@dataclass(frozen=True)
class Creation:
    type: str  # as written: `addObject<Box>` inside namespace Part gives `Box`
    how: str  # literal | template | command
    line: int
    col: int  # of the method's name, from 1


def blank_comments(code: str) -> str:
    """C++ comments replaced by spaces: every position stays where it was."""

    def blank(m: re.Match) -> str:
        return re.sub(r"[^\n]", " ", m[0]) if m["comment"] else m[0]

    return _CPP_TOKEN.sub(blank, code)


def used_namespaces(code: str) -> list[str]:
    return re.findall(r"^\s*using\s+namespace\s+([\w:]+)\s*;", blank_comments(code), re.M)


def cpp_creations(code: str) -> list[Creation]:
    code = blank_comments(code)
    starts = [0] + [m.end() for m in re.finditer("\n", code)]
    raw = [m.span() for m in _CPP_TOKEN.finditer(code) if m["d"] is not None]
    out = []
    for how, pattern in (("literal", _LITERAL), ("template", _TEMPLATE), ("command", _COMMAND)):
        for m in pattern.finditer(code):
            if how == "command" and m["q"] == '"':
                continue  # a plain quote ends the C++ string: that is the literal call
            # in a raw string a plain quote does not end the C++ string: Python source
            in_raw = any(a < m.start() < b for a, b in raw)
            line = bisect_right(starts, m.start())
            out.append(
                Creation(
                    m["type"], "command" if in_raw else how, line, m.start() - starts[line - 1] + 1
                )
            )
    return sorted(out, key=lambda c: (c.line, c.col))


def _used_strings(tree: ast.AST) -> Iterator[ast.Constant]:
    """Every string but those that stand alone (docstrings, code put out of use in quotes)."""
    alone = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in alone:
            yield n


def py_creations(source: str) -> list[Creation]:
    with warnings.catch_warnings():  # old escape sequences in some FreeCAD scripts
        warnings.simplefilter("ignore", SyntaxWarning)
        tree = ast.parse(source)
    out = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Attribute) and node.func.attr in METHODS:
            named = [k.value for k in node.keywords if k.arg == "type"]
            first = (node.args[:1] or named)[:1]
            if first and isinstance(first[0], ast.Constant) and isinstance(first[0].value, str):
                if re.fullmatch(_TYPE, first[0].value):
                    end = node.func  # the name's own place, also in a chain over several lines
                    col = (end.end_col_offset or 0) - len(end.attr) + 1
                    out.add(Creation(first[0].value, "literal", end.end_lineno or 0, col))
    for text in _used_strings(tree):  # often built up in a variable before it is run
        for m in _COMMAND.finditer(text.value):
            out.add(Creation(m["type"], "command", text.lineno, text.col_offset + 1))
    return sorted(out, key=lambda c: (c.line, c.col, c.type))
