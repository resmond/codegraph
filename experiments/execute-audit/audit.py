"""The execute() audit: what recomputing each FreeCAD object type changes besides its result.

    uv run python experiments/execute-audit/audit.py <run> [--out DIR] [--source CHECKOUT]

``run`` is an extraction run with C++ and Python facts (``~/.cache/codegraph/runs/<date>-freecad-
<rev>``); the checkout must be at its revision, because receivers and property flags are read
from the source. Writes ``effects.jsonl`` (one line per object type and effect, with the path from
execute), ``reactions.jsonl`` (what each type does when a shape it refers to changes, or when
another object's execute sets one of its properties) and ``report.md``. No model, no database.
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
from cpp_effects import Audit, Facts, Source, last_name  # noqa: E402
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


def link_names(g, records: list[dict], source: Source) -> set[str]:
    """Property names declared as a link to one object, and never as anything else."""
    link, other = set(), set()
    for path in {r["file"] for r in records if r["t"] == "pymod"}:
        text = "\n".join(source.lines(path))
        for t, n in re.findall(r'addProperty\(\s*"App::Property(\w+)",\s*"(\w+)"', text):
            (link if re.match(r"X?Link(Global|Child|Hidden)?$", t) else other).add(n)
    return link - other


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


def audit(run: Path, root: Path) -> tuple[list[dict], list[str], list[dict]]:
    """(effects, every type looked at, what each type does when a reference of it is rewritten)"""
    g = build_graph(run, "freecad")
    source = Source(lambda p: (root / p).read_text(errors="replace"))
    out, types, reactions = [], [], []

    def add(side: str, type_name: str, found: dict, name, to: list | None = None) -> None:
        if to is None:
            types.append(f"{side} {type_name}")
        sure = {(e.kind, e.what, e.site) for e in found if e.trust == "sure"}
        for e, path in found.items():
            if e.trust != "sure" and (e.kind, e.what, e.site) in sure:
                continue  # reached in two ways: the better one counts
            (out if to is None else to).append(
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
    py = PyAudit(
        records,
        g.rels["PY_CALLS"],
        source,
        property_names(g, records, source),
        links=link_names(g, records, source),
    )
    for c in py.types():
        add("py", c, py.effects(c), str)
        for x in py.extensions(c):  # what FreeCAD runs for an extension added at run time
            if u := facts.by_qname.get(x):
                types.pop()
                add("py", c, cpp.effects(u), facts.name)

    def react(side: str, type_name: str, trigger: str, changed: set[str], found: dict, name, has):
        if found or trigger == "shape":
            row = {"side": side, "type": type_name, "trigger": trigger, "changed": sorted(changed)}
            row["properties"] = len(has)  # how many it has, to judge how specific the answer is
            row["effects"] = []
            add(side, type_name, found, name, row["effects"])
            reactions.append(row)

    set_by_others = {last_name(r["what"]) for r in out if r["kind"] == "other-object"}
    for c in cpp.types():
        if refs := cpp.references(c):
            react(
                "cpp",
                facts.name(c),
                "shape",
                refs,
                cpp.reaction(c, refs),
                facts.name,
                cpp.properties(c),
            )
        for p in sorted(set_by_others & cpp.properties(c)):
            react("cpp", facts.name(c), p, {p}, cpp.reaction(c, {p}), facts.name, cpp.properties(c))
    for c in py.types():
        if refs := py.references(c):
            react("py", c, "shape", refs, py.reaction(c, refs), str, py.declared(c))
        for p in sorted(set_by_others & py.declared(c)):
            react("py", c, p, {p}, py.reaction(c, {p}), str, py.declared(c))
    return out, types, reactions


def knock_on(reactions: list[dict]) -> list[str]:
    """The report's section on what a changed shape sets off in the objects that refer to it."""
    own = {"own-input", "own-result", "own-placement"}
    out = ["", "## Knock-on: what a changed shape sets off in the objects that refer to it", ""]
    out += ["A recompute that changes a shape rewrites the references other objects hold to it,"]
    out += [
        "and each holder then reacts at once, in its `onChanged`, before its own recompute.",
        "",
    ]
    out += ["| Holder | References | Properties of its own it then sets | Beyond itself |"]
    out += ["|---|---|---|---|"]
    shape = [r for r in reactions if r["trigger"] == "shape"]
    for r in sorted(shape, key=lambda r: (r["side"], r["type"])):
        sets = {last_name(e["what"]) for e in r["effects"] if e["kind"] in own}
        sets -= set(r["changed"])
        far = sorted({e["kind"] for e in r["effects"] if e["kind"] in LISTED})
        if sets or far:
            cells = [", ".join(x) for x in (r["changed"], sorted(sets), far)]
            out.append(f"| {r['type']} | " + " | ".join(cells) + " |")
    return out


def report(rows: list[dict], rev: str, reactions: list[dict]) -> str:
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
    return "\n".join(out + knock_on(reactions)) + "\n"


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
    rows, types, reactions = audit(run, root)
    out = Path(a.out or f"~/.cache/codegraph/reports/execute-audit-{run.name}").expanduser()
    out.mkdir(parents=True, exist_ok=True)
    with (out / "effects.jsonl").open("w") as fh:
        fh.writelines(json.dumps(r) + "\n" for r in rows)
    with (out / "reactions.jsonl").open("w") as fh:
        fh.writelines(json.dumps(r) + "\n" for r in reactions)
    (out / "types.json").write_text(json.dumps(types))
    (out / "report.md").write_text(report(rows, rev, reactions))
    print(f"{len(rows)} effects -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
