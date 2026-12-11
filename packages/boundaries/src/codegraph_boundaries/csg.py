"""Boundary B, FreeCAD and OpenSCAD: the CSG format between them (docs/boundaries.md section 4).

Pure rules, like ``rules.py``. Endpoints: ``csg-node:<name>`` (``cylinder``, ``multmatrix``) and
``csg-param:<name>.<param>`` (``cylinder.h``). Both programs touch them:

- OpenSCAD writes the format. A node class's ``toString()`` starts with ``"cylinder("`` or, when
  it does not, the class's ``name()`` returns the name (``ret`` records); the parameter names
  are the ``"... h = "`` literals of ``toString()`` (``callarg`` records). The class DECLARES
  the endpoints; the writing function USES them with ``role: emits``.
- FreeCAD reads it with a PLY grammar: each ``p_*`` handler's docstring is a production, and a
  reserved token followed by ``LPAREN`` is a node (``cylinder_action : cylinder LPAREN ...``).
  The handler USES the node and the parameters it reads from the keyword dict (``p[3]['h']``,
  ``p[3].get('center')``) with ``role: parses``, and records the FreeCAD types it creates
  (``addObject("Part::Cylinder")``) as ``creates``.
- FreeCAD writes it too (``exportCSG.py``): string constants that start with a node name and
  ``(`` are ``role: emits``, with the ``name = `` parameters that follow them.
"""

from __future__ import annotations

import ast
import re

from .rules import Lift

MECHANISM = "process-format"
_HEAD = re.compile(r"^\s*([a-z_]+)\s*\(")
_PARAM = re.compile(r"(\$?[a-z_][a-z0-9_]*)\s*=(?!=)")
NOT_NODES = {"internal_error"}


def _node(lift: Lift, name: str, boundary: str) -> str:
    return lift.endpoint("csg-node", name, "format-node", boundary).uid


def _param(lift: Lift, node: str, param: str, boundary: str) -> str:
    return lift.endpoint("csg-param", f"{node}.{param}", "format-param", boundary).uid


# ---- OpenSCAD: the writer ---------------------------------------------------------------------


def _class_of(usr: str, method: str) -> str | None:
    marker = f"@F@{method}#"
    return usr.split(marker, 1)[0] if marker in usr else None


def _site_key(site: str) -> tuple[str, int, int]:
    f, line, col = site.rsplit(":", 2)
    return f, int(line), int(col)


def openscad_writers(lift: Lift, rets: list[dict], callargs: list[dict], boundary: str) -> None:
    """Node names and parameter names from the node classes' ``toString()`` and ``name()``."""
    strings: dict[str, list[tuple[str, str, str]]] = {}  # class -> (site, text, function usr)
    for c in callargs:
        cls = _class_of(c["src"], "toString")
        if cls is None:
            continue
        for a in c["args"]:
            if a and "s" in a:
                strings.setdefault(cls, []).append((c["site"], a["s"], c["src"]))
    names: dict[str, list[tuple[str, str, str]]] = {}
    for r in rets:
        cls = _class_of(r["src"], "name")
        if cls is not None and r["s"] not in NOT_NODES:
            names.setdefault(cls, []).append((r["site"], r["s"], r["src"]))
    for cls in sorted(set(strings) | set(names)):
        texts = sorted(set(strings.get(cls, [])), key=lambda t: _site_key(t[0]))
        heads = [(site, m.group(1), fn) for site, s, fn in texts if (m := _HEAD.match(s))]
        written = heads[:1] or names.get(cls, [])
        if not written:
            continue
        params = sorted({p for _site, s, _fn in texts for p in _PARAM.findall(s)})
        for site, node, fn in written:
            uid = _node(lift, node, boundary)
            ev = [site.rsplit(":", 1)[0]]
            lift.link(
                "DECLARES", "Class", cls, uid, mechanism=MECHANISM, evidence=ev, trust="exact"
            )
            lift.link(
                "USES",
                "Function",
                fn,
                uid,
                role="emits",
                mechanism=MECHANISM,
                evidence=ev,
                trust="exact",
                params=params,
            )
            for p in params:
                puid = _param(lift, node, p, boundary)
                lift.link(
                    "DECLARES", "Class", cls, puid, mechanism=MECHANISM, evidence=ev, trust="exact"
                )
            lift.notes["openscad_nodes"] += 1


# ---- FreeCAD: the PLY grammar and the exporter -------------------------------------------------


def _functions(tree: ast.Module, module_id: str):
    """(id, FunctionDef) for every def, with ids as cg-extract-py writes them."""
    stack = [(n, module_id) for n in tree.body]
    while stack:
        n, parent = stack.pop()
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            nid = f"{parent}.{n.name}"
            if not isinstance(n, ast.ClassDef):
                yield nid, n
            stack.extend((ch, nid) for ch in n.body)


def reserved_tokens(text: str) -> set[str]:
    """PLY's ``reserved = (...)`` tuple from a token-rules module."""
    for n in ast.parse(text).body:
        if (
            isinstance(n, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "reserved" for t in n.targets)
            and isinstance(n.value, (ast.Tuple, ast.List))
        ):
            return {e.value for e in n.value.elts if isinstance(e, ast.Constant)}
    return set()


def _keyword_reads(fn: ast.AST) -> set[str]:
    """Keys read from a production's values: ``p[3]['h']``, ``p[3].get('center', ...)``."""
    out = set()
    for n in ast.walk(fn):
        if (
            isinstance(n, ast.Subscript)
            and isinstance(n.value, ast.Subscript)
            and isinstance(n.value.value, ast.Name)
            and n.value.value.id == "p"
            and isinstance(n.slice, ast.Constant)
            and isinstance(n.slice.value, str)
        ):
            out.add(n.slice.value)
        elif (
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr == "get"
            and isinstance(n.func.value, ast.Subscript)
            and isinstance(n.func.value.value, ast.Name)
            and n.func.value.value.id == "p"
            and n.args
            and isinstance(n.args[0], ast.Constant)
            and isinstance(n.args[0].value, str)
        ):
            out.add(n.args[0].value)
    return out


def _creates(fn: ast.AST) -> list[str]:
    out = set()
    for n in ast.walk(fn):
        if (
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr == "addObject"
            and n.args
            and isinstance(n.args[0], ast.Constant)
            and isinstance(n.args[0].value, str)
        ):
            out.add(n.args[0].value)
    return sorted(out)


def ply_grammar(
    lift: Lift, path: str, module_id: str, text: str, reserved: set[str], boundary: str
) -> set[str]:
    """Handlers of a PLY grammar module -> USES {role: parses}. Returns the node names."""
    nodes: set[str] = set()
    for fid, fn in _functions(ast.parse(text), module_id):
        doc = ast.get_docstring(fn) if fn.name.startswith("p_") else None
        if not doc:
            continue
        words = doc.replace("|", " ").split()
        found = {w for i, w in enumerate(words[:-1]) if w in reserved and words[i + 1] == "LPAREN"}
        if not found:
            continue
        reads = sorted(_keyword_reads(fn))
        creates = _creates(fn)
        ev = [f"{path}:{fn.lineno}"]
        for node in sorted(found):
            nodes.add(node)
            uid = _node(lift, node, boundary)
            lift.link(
                "USES",
                "PyFunc",
                fid,
                uid,
                role="parses",
                mechanism=MECHANISM,
                evidence=ev,
                trust="exact",
                params=reads,
                creates=creates,
            )
            if len(found) == 1:  # the keyword dict belongs to this node
                for p in reads:
                    lift.link(
                        "USES",
                        "PyFunc",
                        fid,
                        _param(lift, node, p, boundary),
                        role="parses",
                        mechanism=MECHANISM,
                        evidence=ev,
                        trust="exact",
                    )
            lift.notes["freecad_parsed_nodes"] += 1
    return nodes


def csg_emitters(
    lift: Lift, path: str, module_id: str, text: str, nodes: set[str], boundary: str
) -> None:
    """String constants written by an exporter: ``"cylinder($fn = 0, " + ... + ", h = "``."""
    for fid, fn in _functions(ast.parse(text), module_id):
        consts = sorted(
            (
                (n.lineno, n.col_offset, n.value)
                for n in ast.walk(fn)
                if isinstance(n, ast.Constant) and isinstance(n.value, str)
            ),
        )
        # constants of nested defs belong to them: drop those inside nested functions
        nested = {
            (m.lineno, m.end_lineno)
            for m in ast.walk(fn)
            if m is not fn and isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        emitted: dict[str, tuple[set[str], list[str]]] = {}
        current = None
        for line, _col, s in consts:
            if any(a <= line <= (b or a) for a, b in nested):
                continue
            m = _HEAD.match(s)
            if m and m.group(1) in nodes:
                current = m.group(1)
                ps, ev = emitted.setdefault(current, (set(), []))
                if len(ev) < 20:
                    ev.append(f"{path}:{line}")
            if current is not None:
                emitted[current][0].update(_PARAM.findall(s))
        for node, (params, ev) in sorted(emitted.items()):
            uid = _node(lift, node, boundary)
            lift.link(
                "USES",
                "PyFunc",
                fid,
                uid,
                role="emits",
                mechanism=MECHANISM,
                evidence=ev,
                trust="exact",
                params=sorted(params),
            )
            for p in sorted(params):
                lift.link(
                    "USES",
                    "PyFunc",
                    fid,
                    _param(lift, node, p, boundary),
                    role="emits",
                    mechanism=MECHANISM,
                    evidence=ev[:1],
                    trust="exact",
                )
            lift.notes["freecad_emitted_nodes"] += 1
