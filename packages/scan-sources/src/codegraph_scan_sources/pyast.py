"""Refresh the generated parts of scan-sources/python-ast.output.yaml.

What Python's ``ast`` module offers comes from two places: the running interpreter's ``ast``
module (the node classes that exist, how they derive from each other, and each class's grammar
line in ``__doc__``) and the library reference page ``Doc/library/ast.rst`` of the same release
(the documented meaning of each class, function and attribute). Fetch the page for the
interpreter's tag, e.g.
https://raw.githubusercontent.com/python/cpython/v3.13.18/Doc/library/ast.rst

What we consume is found in the watched files (the group's ``token``). Hand-written fields
(``use``, ``maps_to``, ``note``, ``name_clash``) are kept per element.
"""

from __future__ import annotations

import ast
import re
import sys

from . import watched_text
from .libclang import _consumed, _merge

# Abstract classes of the grammar: a node's category is the one it derives from.
ABSTRACT = (
    "mod", "stmt", "expr", "expr_context", "boolop", "operator", "unaryop", "cmpop",
    "excepthandler", "pattern", "type_ignore", "type_param",
)  # fmt: skip
NOT_OUTPUT = {"main"}  # the module's command line, not something a caller gets back


def _plain(text: str) -> str:
    """RST to plain text: roles, literals and emphasis markers dropped."""
    text = re.sub(r":\w+:`!?~?([^`<]*?)\s*<[^>]*>`", r"\1", text)  # :ref:`text <target>`
    text = re.sub(r":pep:`(\d+)`", r"PEP \1", text)
    text = re.sub(r":\w+:`!?~?(?:ast\.)?([^`]*)`", r"\1", text)
    text = text.replace("``", "").replace("**", "")
    text = re.sub(r"(?<!\w)\*([^*\s][^*]*)\*(?!\w)", r"\1", text)
    return " ".join(text.split())


def _first_sentence(text: str) -> str:
    text = _plain(text)
    m = re.match(r"(.+?[.:])(\s|$)", text)
    return (m.group(1) if m else text).strip()


def rst_entries(rst: str, directive: str) -> dict[str, str]:
    """name -> first sentence, for every ``.. <directive>::`` in the page. One directive may
    name several (continuation lines aligned under the first); each gets the same sentence."""
    out: dict[str, str] = {}
    lines = rst.splitlines()
    i = 0
    pat = re.compile(r"^(\s*)\.\. " + directive + r"::\s+(.*)$")
    while i < len(lines):
        m = pat.match(lines[i])
        if not m:
            i += 1
            continue
        indent = len(m.group(1))
        heads = [m.group(2)]
        i += 1
        while i < len(lines) and lines[i].strip() and not lines[i].lstrip().startswith(".."):
            if len(lines[i]) - len(lines[i].lstrip()) > indent + 3:  # continuation line
                heads.append(lines[i].strip())
                i += 1
            else:
                break
        para: list[str] = []
        while i < len(lines) and not lines[i].strip():
            i += 1
        while i < len(lines) and lines[i].strip() and not lines[i].lstrip().startswith(".."):
            para.append(lines[i].strip())
            i += 1
        doc = _first_sentence(" ".join(para))
        for h in heads:
            name = re.match(r"[\w.]+", h).group(0).removeprefix("ast.")
            out.setdefault(name, doc)
    return out


def _category(cls: type) -> str:
    import _ast

    name = cls.__name__
    if not hasattr(_ast, name):
        return "deprecated"
    if name == "AST" or name in ABSTRACT:
        return "abstract"
    for base in cls.__mro__[1:]:
        if base.__name__ in ABSTRACT:
            return base.__name__
    return "node"


def node_classes() -> list[type]:
    return sorted(
        (
            c
            for n in dir(ast)
            if not n.startswith("_")
            and isinstance(c := getattr(ast, n), type)
            and issubclass(c, ast.AST)
        ),
        key=lambda c: c.__name__,
    )


def helpers() -> list[str]:
    return sorted(
        n
        for n in dir(ast)
        if not n.startswith("_")
        and n not in NOT_OUTPUT
        and callable(o := getattr(ast, n))
        and getattr(o, "__module__", "") == "ast"
        and not (isinstance(o, type) and issubclass(o, ast.AST))
    )


def _signature(cls: type) -> str | None:
    doc = (cls.__doc__ or "").strip()
    first = doc.split("\n")[0]
    if "=" in first or "(" not in first:  # abstract "stmt = A(...) | B(...)"; no fields
        return None
    return " ".join(doc.split())


def _undocumented(cls: type) -> str:
    """The page documents abstract classes only by their sections; say what they are."""
    if _category(cls) == "deprecated":
        return "Deprecated; the parser no longer produces it (kept so that old code imports)."
    return f"Abstract: the base of every {cls.__name__} node; never produced itself."


def refresh(doc: dict, rst: str) -> dict:
    """``doc`` with its generated groups rebuilt from the interpreter's ``ast`` and ``rst``."""
    classes = rst_entries(rst, "class")
    functions = rst_entries(rst, "function")
    attributes = rst_entries(rst, "attribute")
    texts = watched_text(doc)
    groups = {g["id"]: g for g in doc["groups"]}
    v = sys.version_info

    def build(gid: str, rows: list[dict]) -> None:
        g = groups[gid]
        old = {e["name"]: e for e in g["elements"]}
        out = []
        for r in rows:
            files = _consumed(g, r["name"], texts)
            r = {k: x for k, x in r.items() if x not in (None, "")}
            r["consumed"] = bool(files)
            if files:
                r["consumed_in"] = files
            out.append(_merge(old, r))
        g["elements"] = out

    build(
        "node-classes",
        [
            {
                "name": c.__name__,
                "category": _category(c),
                "signature": _signature(c),
                "doc": classes.get(c.__name__) or _undocumented(c),
            }
            for c in node_classes()
        ],
    )
    build(
        "helpers",
        [{"name": n, "doc": functions.get(n) or classes.get(n, "")} for n in helpers()],
    )
    build(
        "node-attributes",
        [
            {"name": n, "doc": attributes[n]}
            for n in ("lineno", "col_offset", "end_lineno", "end_col_offset", "type_comment")
        ]
        + [{"name": n, "doc": attributes[n]} for n in ("_fields", "_field_types")],
    )
    doc["version"] = f"Python {v.major}.{v.minor}.{v.micro} (CPython, uv-managed); module ast"
    return doc
