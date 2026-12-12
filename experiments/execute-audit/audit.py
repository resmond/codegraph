"""The execute() audit: what recomputing each FreeCAD object type changes besides its result.

    uv run python experiments/execute-audit/audit.py <run> [--out DIR] [--source CHECKOUT]

``run`` is an extraction run with C++ and Python facts (``~/.cache/codegraph/runs/<date>-freecad-
<rev>``); the checkout must be at its revision, because receivers and property flags are read
from the source. Writes ``effects.jsonl`` (one line per object type and effect, with the path from
execute) and ``report.md``. No model, no database.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from codegraph_schema.projects import load_project  # noqa: E402
from codegraph_store.model import build_graph  # noqa: E402
from cpp_effects import Audit, Facts, Source  # noqa: E402
from py_effects import PyAudit  # noqa: E402

KINDS = {  # in the order a reader should worry
    "document": "Creates, deletes or copies objects, recomputes the document, or uses transactions",
    "other-object": "Sets a property of another object",
    "other-structure": "Adds or removes a property of another object",
    "other-touch": "Touches, recomputes or un-touches another object",
    "property-by-pointer": "Sets a property through a pointer: usually another object's",
    "preference": "Writes user preferences",
    "global": "Writes a global or static variable",
    "file": "Writes or deletes files",
    "process": "Starts a program",
    "gui": "Calls the GUI",
    "other-view": "Changes another object's display",
    "view": "Changes its own display",
    "self-recompute": "Recomputes itself from inside its own recompute",
    "structure": "Adds or removes its own properties",
    "own-input": "Sets its own properties that are not outputs",
    "link-update": "FreeCAD rewrites other objects' references to its shape (by design)",
    "new-object": "Fills in an object it has just created",
    "other-state": "Changes a plain member of another object (often a cache)",
    "own-placement": "Sets its own Placement",
    "own-result": "Sets its own outputs",
    "own-state": "Changes its own plain members",
}
LISTED = list(KINDS)[: list(KINDS).index("own-input")]


def property_names(g, records: list[dict], source: Source) -> set[str]:
    names = {
        s["name"]
        for s in g.symbols.values()
        if s["label"] == "Field" and re.search(r"Property[A-Z]\w+$", s.get("type") or "")
    }
    for path in {r["file"] for r in records if r["t"] == "pymod"}:
        text = "\n".join(source.lines(path))
        names |= set(re.findall(r'addProperty\(\s*"App::Property\w+",\s*"(\w+)"', text))
    return {n for n in names if not n.startswith("_")}


def audit(run: Path, root: Path) -> tuple[list[dict], list[str]]:
    """(effects, every type looked at)"""
    g = build_graph(run, "freecad")
    source = Source(lambda p: (root / p).read_text(errors="replace"))
    out, types = [], []

    def add(side: str, type_name: str, found: dict, name) -> None:
        types.append(f"{side} {type_name}")
        sure = {(e.kind, e.what, e.site) for e in found if e.trust == "sure"}
        for e, path in found.items():
            if e.trust != "sure" and (e.kind, e.what, e.site) in sure:
                continue  # reached in two ways: the better one counts
            out.append(
                {
                    "side": side,
                    "type": type_name,
                    "kind": e.kind,
                    "what": e.what,
                    "site": e.site,
                    "trust": e.trust,
                    "path": [name(p) for p in path],
                }
            )

    facts = Facts.of(g)
    cpp = Audit(facts, source)
    for c in cpp.types():
        add("cpp", facts.name(c), cpp.effects(c), facts.name)
    records = [json.loads(x) for x in (run / "python.jsonl").open()]
    py = PyAudit(records, g.rels["PY_CALLS"], source, property_names(g, records, source))
    for c in py.types():
        add("py", c, py.effects(c), str)
    return out, types


def report(rows: list[dict], rev: str) -> str:
    out = [f"# What execute() changes besides its result ({rev})", ""]
    types = {(r["side"], r["type"]) for r in rows}
    out += [f"{len(types)} object types with an effect of any kind.", ""]
    out += ["| Effect | Types | Places | `sure` places |", "|---|---|---|---|"]
    by = defaultdict(lambda: defaultdict(list))
    for r in rows:
        by[r["kind"]][(r["site"], r["what"])].append(r)
    for k, text in KINDS.items():
        if by[k]:
            n = len({r["type"] for v in by[k].values() for r in v})
            sure = sum(any(r["trust"] == "sure" for r in v) for v in by[k].values())
            out.append(f"| {text} (`{k}`) | {n} | {len(by[k])} | {sure} |")
    for k in LISTED:
        if not by[k]:
            continue
        out += ["", f"## {KINDS[k]} (`{k}`)", ""]
        out += ["| What | Where | Trust | Types | Path |", "|---|---|---|---|---|"]
        for (site, what), v in sorted(
            by[k].items(), key=lambda i: (i[1][0]["trust"] != "sure", -len(i[1]), i[0])
        ):
            names = sorted(r["type"] for r in v)
            shown = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
            path = " > ".join(".".join(re.split(r"::|\.", p)[-2:]) for p in v[0]["path"])
            out.append(f"| `{what}` | {site} | {v[0]['trust']} | {shown} | {path} |")
    return "\n".join(out) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("run")
    ap.add_argument("--out", help="default: <cache>/reports/execute-audit-<run>")
    ap.add_argument("--source", help="the checkout (default: the profile's root)")
    ap.add_argument("--force", action="store_true", help="go on at another revision")
    a = ap.parse_args()
    run = Path(a.run).expanduser()
    root = Path(a.source or load_project("freecad").root).expanduser()
    rev = json.loads((run / "runs.jsonl").open().readline())["rev"]
    git = ["git", "-C", str(root)]
    head = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True).stdout
    if not head.startswith(rev.rsplit("g", 1)[-1]) and not a.force:
        print(f"{root} is at {head[:10]}, the run at {rev}: check it out, or --force")
        return 2
    rows, types = audit(run, root)
    out = Path(a.out or f"~/.cache/codegraph/reports/execute-audit-{run.name}").expanduser()
    out.mkdir(parents=True, exist_ok=True)
    with (out / "effects.jsonl").open("w") as fh:
        fh.writelines(json.dumps(r) + "\n" for r in rows)
    (out / "types.json").write_text(json.dumps(types))
    (out / "report.md").write_text(report(rows, rev))
    print(f"{len(rows)} effects -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
