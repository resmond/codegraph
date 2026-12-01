"""Python ast extractor: a project's .py files -> one JSONL file of fact records.

uv run cg-extract-py --out ~/.cache/codegraph/runs/<run> [--project freecad|nodegraphqt|...]

Which files, and how a path becomes a module id, come from the project profile
(codegraph_schema/projects/<name>.toml, [python]).
"""

from __future__ import annotations

import argparse
import ast
import subprocess
import sys
from pathlib import Path

from codegraph_schema import SCHEMA_VERSION, JsonlWriter
from codegraph_schema.projects import DEFAULT_PROJECT, Project, load_project, names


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


def _extract(w: JsonlWriter, rel: str, tree: ast.Module, strip_prefix: str = "src/") -> None:
    mod = _module_name(rel, strip_prefix)
    w.write(
        {
            "t": "pymod",
            "id": mod,
            "file": rel,
            "lines": max((getattr(n, "end_lineno", 0) or 0 for n in tree.body), default=0),
            "doc": (ast.get_docstring(tree) or "")[:200],
        }
    )

    def visit(node, parent_id: str, in_class: bool) -> None:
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
                    }
                )
                visit(n, cid, True)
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
                visit(n, fid, False)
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
                visit(n, parent_id, in_class)

    visit(tree, mod, False)


def _rev(root: Path) -> str:
    out = subprocess.run(
        ["git", "-C", str(root), "describe", "--tags", "--always"], capture_output=True, text=True
    )
    return out.stdout.strip()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--project", default=DEFAULT_PROJECT, help=f"profile name: {', '.join(names())}"
    )
    ap.add_argument("--root", "--freecad", dest="root", default=None, help="checkout")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    proj, out = load_project(a.project, a.root), Path(a.out).expanduser()
    files = _files(proj)
    bad = 0
    with JsonlWriter(out / "python.jsonl") as w:
        w.write(
            {
                "t": "run",
                "tool": "extract-py",
                "schema": SCHEMA_VERSION,
                "project": proj.name,
                "rev": _rev(proj.root),
                "files": len(files),
            }
        )
        for rel in files:
            try:
                tree = ast.parse((proj.root / rel).read_bytes(), filename=rel)
            except (SyntaxError, ValueError) as exc:
                bad += 1
                w.write({"t": "pyerror", "file": rel, "error": str(exc)[:200]})
                continue
            _extract(w, rel, tree, proj.python_strip_prefix)
    print(f"python: {len(files)} files, {bad} unparsable, {w.count} records -> {w.path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
