"""Python ast extractor: a project's .py files -> one JSONL file of fact records.

uv run cg-extract-py --out ~/.cache/codegraph/runs/<run> [--project freecad|nodegraphqt|...]

Which files, and how a path becomes a module id, come from the project profile
(codegraph_schema/projects/<name>.toml, [python]).

Calls (schema 0.5, brief 2026-12-07-python-calls Part A): every ``ast.Call`` becomes a ``pycall``
record from the enclosing function (or class body, or module) with a resolution tier:
- ``local``: a name defined at the top of the same module (``f()``, ``C()``, ``C.m()``);
- ``import``: a name bound by an import anywhere in the module (``x.f()``, ``f()`` after
  ``from x import f``); ``target`` is the dotted name, resolved against the project by the loader;
- ``self``: ``self.m()`` / ``cls.m()`` in a method; the loader finds ``m`` in the class or its
  bases (``pyclass.base_ids``);
- ``name``: anything else (``obj.recompute()``), kept by name for the boundary lift.
Calls to builtins (``len``, ``print``) that no import or definition shadows are not recorded.

Control flow (schema 0.6, brief-2026-12-11-code-paths-and-trace-points): every function's basic
blocks and the edges between them go to ``flow.jsonl`` (``pyblock`` / ``pyflow`` records, see
``flow.py``); the loader takes them when the profile's ``[flow] load`` is true or with
``cg-load --flow``.

State access (schema 0.7): ``pyattr`` records, one per function, base, attribute and direction,
with ``ops`` and ``lines``. Attributes of ``self`` / ``cls`` in a method are written
(``assign``, ``augment``, ``del``; ``item`` for ``self.x[k] = v`` or ``self.x.y = v``; ``call``
for a call of a mutating container method, ``self.x.append(v)``, by name: MUTATING) or read; a
class body's own assignments are ``define`` writes. Writes and reads of any other object's
attribute (``obj.Label = "x"``) are kept with ``base`` as source text; the boundary lift joins
them to the C++ side by name. ``self.m()`` and ``obj.m()`` are calls (``pycall``), not attribute
reads. The loader finds each field's class.
"""

from __future__ import annotations

import argparse
import ast
import builtins
import subprocess
import sys
from pathlib import Path

from codegraph_schema import SCHEMA_VERSION, JsonlWriter, streams
from codegraph_schema.projects import DEFAULT_PROJECT, Project, load_project
from codegraph_schema.rules import rules_of

from . import flow
from .receivers import Origins, Scope, SelfAttrs, class_attrs, scope_of


def _files(p: Project) -> list[str]:
    if not p.python_paths:
        return []
    out = subprocess.run(
        ["git", "-C", str(p.root), "ls-files", *p.python_paths],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    return [f for f in out if not f.startswith(p.python_exclude)] if p.python_exclude else out


def _module_name(rel: str, strip_prefix: str = "src/") -> str:
    return rel.removeprefix(strip_prefix).removesuffix(".py").replace("/", ".")


BUILTINS = frozenset(dir(builtins))
MAX_CALLEE = 120


def _relative(mod: str, dotted: str) -> str:
    """``from .x import y`` in module ``mod`` -> absolute dotted name (same rule as the loader)."""
    level = len(dotted) - len(dotted.lstrip("."))
    if not level:
        return dotted
    base = mod.split(".")[:-level]
    rest = dotted.lstrip(".")
    return ".".join([*base, rest] if rest else base)


def _import_table(mod: str, tree: ast.Module) -> dict[str, str]:
    """Names bound by imports anywhere in the module -> the dotted name they stand for."""
    table: dict[str, str] = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.asname:
                    table[a.asname] = a.name
                else:
                    head = a.name.split(".")[0]
                    table[head] = head
        elif isinstance(n, ast.ImportFrom):
            base = _relative(mod, "." * n.level + (n.module or ""))
            for a in n.names:
                if a.name != "*":
                    table[a.asname or a.name] = f"{base}.{a.name}" if base else a.name
    return table


def _dotted(node: ast.expr) -> list[str] | None:
    """``a.b.c`` -> ["a", "b", "c"]; None if the chain does not start with a plain name."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    parts.append(node.id)
    return parts[::-1]


MUTATING = frozenset(
    "append extend insert pop remove clear update add discard setdefault sort reverse popitem"
    " appendleft extendleft popleft".split()
)


def _walk_scope(body):
    """Nodes of ``body`` with their parents, not descending into nested functions or classes."""
    stack = [(n, None) for n in body]
    while stack:
        n, parent = stack.pop()
        yield n, parent
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        stack.extend((ch, n) for ch in ast.iter_child_nodes(n))


def _attrs(body, src: str, cls: str | None, origin=lambda n: None) -> list[dict]:
    """``pyattr`` records for one scope (see the module docstring)."""
    acc: dict[tuple[str, str, bool], dict] = {}

    def add(base: str, name: str, write: bool, op: str | None, line: int, node=None) -> None:
        new = (base, name, write) not in acc
        recv = origin(node) if new and node is not None else None
        r = acc.setdefault(
            (base, name, write),
            {
                "t": "pyattr",
                "src": src,
                "cls": cls,
                "base": base,
                "name": name,
                "write": write,
                "ops": set(),
                "lines": [],
                **({"recv": recv} if recv else {}),
            },
        )
        if op:
            r["ops"].add(op)
        r["lines"].append(line)

    for n, parent in _walk_scope(body):
        if not isinstance(n, ast.Attribute):
            continue
        own = cls is not None and isinstance(n.value, ast.Name) and n.value.id in ("self", "cls")
        if isinstance(n.ctx, (ast.Store, ast.Del)):
            op = (
                "del"
                if isinstance(n.ctx, ast.Del)
                else ("augment" if isinstance(parent, ast.AugAssign) else "assign")
            )
            if own:
                add(n.value.id, n.attr, True, op, n.lineno)
            else:
                # self.x.y = v is also an item write of self.x, recorded when the walk gets there
                add(ast.unparse(n.value)[:MAX_CALLEE], n.attr, True, op, n.lineno, n.value)
            continue
        if isinstance(parent, ast.Call) and parent.func is n:
            continue  # self.m(), obj.m(): a call
        if not own:
            if not isinstance(n.value, ast.Constant):
                add(ast.unparse(n.value)[:MAX_CALLEE], n.attr, False, None, n.lineno, n.value)
            continue
        if isinstance(parent, ast.Subscript) and parent.value is n:
            if isinstance(parent.ctx, (ast.Store, ast.Del)):
                add(n.value.id, n.attr, True, "item", n.lineno)
                continue
        elif isinstance(parent, ast.Attribute) and parent.value is n:
            if isinstance(parent.ctx, (ast.Store, ast.Del)):
                add(n.value.id, n.attr, True, "item", n.lineno)
                continue
            if parent.attr in MUTATING:
                add(n.value.id, n.attr, True, "call", n.lineno)
                continue
        add(n.value.id, n.attr, False, None, n.lineno)
    out = []
    for r in acc.values():
        r["ops"] = sorted(r["ops"])
        if not r["ops"]:
            del r["ops"]
        out.append(r)
    return out


def _class_defines(cls: ast.ClassDef, cid: str) -> list[dict]:
    """A class body's own assignments (``x = 1``, ``x: int``): ``define`` writes."""
    lines: dict[str, list[int]] = {}
    for n in cls.body:
        targets = (
            n.targets
            if isinstance(n, ast.Assign)
            else [n.target]
            if isinstance(n, (ast.AnnAssign, ast.AugAssign))
            else []
        )
        for t in targets:
            for x in ast.walk(t):
                if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store):
                    lines.setdefault(x.id, []).append(n.lineno)
    return [
        {
            "t": "pyattr",
            "src": cid,
            "cls": cid,
            "base": "class",
            "name": k,
            "write": True,
            "ops": ["define"],
            "lines": v,
        }
        for k, v in lines.items()
    ]


def _calls(body):
    """The ast.Call nodes in ``body``, not descending into nested functions or classes."""
    stack = list(body)
    while stack:
        n = stack.pop()
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for d in n.decorator_list:  # decorators run in the enclosing scope
                stack.append(d)
            continue
        if isinstance(n, ast.Call):
            yield n
        stack.extend(ast.iter_child_nodes(n))


def _extract(
    w: JsonlWriter,
    rel: str,
    tree: ast.Module,
    strip_prefix: str = "src/",
    fw: JsonlWriter | None = None,
) -> None:
    mod = _module_name(rel, strip_prefix)
    imports = _import_table(mod, tree)
    local = {
        n.name
        for n in tree.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    }

    def resolve(parts: list[str]) -> tuple[str, str] | None:
        head, rest = parts[0], parts[1:]
        if head in local:
            return "local", ".".join([mod, head, *rest])
        if head in imports:
            return "import", ".".join([imports[head], *rest])
        return None

    origins = Origins(resolve)
    module_scope = scope_of(tree.body)

    def calls(body, src: str, cls: str | None, scope: Scope) -> None:
        for c in _calls(body):
            parts = _dotted(c.func)
            rec = {
                "t": "pycall",
                "src": src,
                "line": c.lineno,
                "col": c.col_offset,
                "callee": ast.unparse(c.func)[:MAX_CALLEE],
            }

            def recv(c=c) -> dict:
                got = origins.of(c.func.value, scope) if isinstance(c.func, ast.Attribute) else None
                return {"recv": got} if got else {}

            if parts is None:  # f()(), x[0](), "".join(): by name only
                name = c.func.attr if isinstance(c.func, ast.Attribute) else ""
                if not name:
                    continue
                w.write(rec | {"tier": "name", "name": name} | recv())
                continue
            if cls and len(parts) == 2 and parts[0] in ("self", "cls"):
                w.write(
                    rec
                    | {"tier": "self", "cls": cls, "name": parts[1]}
                    | origins.arguments(c, scope)
                )
                continue
            res = resolve(parts)
            if res:
                extra = origins.arguments(c, scope)
                if res[0] == "import":
                    extra |= recv()
                w.write(rec | {"tier": res[0], "target": res[1], "name": parts[-1]} | extra)
            elif len(parts) == 1 and parts[0] in BUILTINS:
                continue
            else:
                extra = recv()
                if len(parts) == 1 and (fn := origins.of(c.func, scope)):  # f(x), f a parameter
                    extra = {"fn": fn} | origins.arguments(c, scope)
                w.write(rec | {"tier": "name", "name": parts[-1]} | extra)

    w.write(
        {
            "t": "pymod",
            "id": mod,
            "file": rel,
            "lines": max((getattr(n, "end_lineno", 0) or 0 for n in tree.body), default=0),
            "doc": (ast.get_docstring(tree) or "")[:200],
        }
    )

    def visit(
        node, parent_id: str, in_class: bool, scope: Scope, attrs: SelfAttrs | None = None
    ) -> None:
        scopes = {}  # all methods first: self.x may be assigned in a later one
        if in_class:
            for n in ast.iter_child_nodes(node):
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    scopes[n] = scope_of(n.body, scope, n, f"{parent_id}.{n.name}", attrs)
            for name, recv in origins.fields(attrs).items():
                w.write({"t": "pyfield", "cls": parent_id, "name": name, "recv": recv})
        for n in ast.iter_child_nodes(node):
            if isinstance(n, ast.ClassDef):
                cid = f"{parent_id}.{n.name}"
                w.write(
                    {
                        "t": "pyclass",
                        "id": cid,
                        "name": n.name,
                        "parent": parent_id,
                        "file": rel,
                        "line": n.lineno,
                        "end": n.end_lineno,
                        "bases": [ast.unparse(b) for b in n.bases],
                        "base_ids": [
                            r[1] for b in n.bases if (p := _dotted(b)) and (r := resolve(p))
                        ],
                    }
                )
                calls(n.body, cid, None, scope)  # class-body statements run once, at class creation
                for r in _class_defines(n, cid):
                    w.write(r)
                visit(n, cid, True, scope, class_attrs(cid, n.body, scope))
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                fid = f"{parent_id}.{n.name}"
                cc = 1 + sum(
                    isinstance(
                        x,
                        (
                            ast.If,
                            ast.For,
                            ast.While,
                            ast.Try,
                            ast.With,
                            ast.BoolOp,
                            ast.IfExp,
                            ast.ExceptHandler,
                            ast.comprehension,
                        ),
                    )
                    for x in ast.walk(n)
                )
                w.write(
                    {
                        "t": "pyfunc",
                        "id": fid,
                        "name": n.name,
                        "parent": parent_id,
                        "method": in_class,
                        "file": rel,
                        "line": n.lineno,
                        "end": n.end_lineno,
                        "args": len(n.args.args),
                        "cc": cc,
                        "decorators": [ast.unparse(d) for d in n.decorator_list],
                    }
                )
                own = scopes.get(n) or scope_of(n.body, scope, n, fid)
                if ret := origins.returned(n.body, own):
                    w.write({"t": "pyret", "src": fid, "recv": ret})
                calls(n.body, fid, parent_id if in_class else None, own)
                for r in _attrs(
                    n.body,
                    fid,
                    parent_id if in_class else None,
                    lambda x, own=own: origins.of(x, own),
                ):
                    w.write(r)
                if fw is not None:
                    for r in flow.records(fid, n):
                        fw.write(r)
                visit(n, fid, False, own)
            elif isinstance(n, ast.Import):
                for a in n.names:
                    w.write(
                        {"t": "edge", "k": "imports", "src": mod, "dst": a.name, "line": n.lineno}
                    )
            elif isinstance(n, ast.ImportFrom):
                base = ("." * n.level) + (n.module or "")
                w.write(
                    {
                        "t": "edge",
                        "k": "imports",
                        "src": mod,
                        "dst": base,
                        "names": [a.name for a in n.names][:50],
                        "line": n.lineno,
                    }
                )
            else:
                visit(n, parent_id, in_class, scope, attrs)

    calls(tree.body, mod, None, module_scope)
    for r in _attrs(
        tree.body, mod, None, lambda x: origins.of(x, module_scope)
    ):  # module-level writes to other objects' attributes
        w.write(r)
    visit(tree, mod, False, module_scope)


def _rev(root: Path) -> str:
    out = subprocess.run(
        ["git", "-C", str(root), "describe", "--tags", "--always"], capture_output=True, text=True
    )
    return out.stdout.strip()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    streams.add_argument(ap)
    ap.add_argument(
        "--project", default=DEFAULT_PROJECT, help="profile name, of the stream's (cg-project list)"
    )
    ap.add_argument("--root", "--freecad", dest="root", default=None, help="checkout")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    proj, out = load_project(a.project, a.root), Path(a.out).expanduser()
    files = _files(proj)
    bad = 0
    run = {
        "t": "run",
        "tool": "extract-py",
        "schema": SCHEMA_VERSION,
        "rules": rules_of("codegraph_extract_py", proj),
        "project": proj.name,
        "rev": _rev(proj.root),
        "files": len(files),
    }
    with JsonlWriter(out / "python.jsonl") as w, JsonlWriter(out / "flow.jsonl") as fw:
        w.write(run)
        fw.write(run)
        for rel in files:
            try:
                tree = ast.parse((proj.root / rel).read_bytes(), filename=rel)
            except (SyntaxError, ValueError) as exc:
                bad += 1
                w.write({"t": "pyerror", "file": rel, "error": str(exc)[:200]})
                continue
            _extract(w, rel, tree, proj.python_strip_prefix, fw)
    print(f"python: {len(files)} files, {bad} unparsable, {w.count} records -> {w.path}")
    print(f"flow: {fw.count} records -> {fw.path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
