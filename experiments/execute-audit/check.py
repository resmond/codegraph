"""Run FreeCAD's test modules under observe.py and compare with an audit.

    uv run python experiments/execute-audit/check.py <audit dir> [--modules M ...] [--reuse]

Needs a built FreeCAD (``build/release``). Each module runs in its own folder under the audit
directory, with its own FreeCAD home, so neither the checkout nor the user's settings change.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from codegraph_schema.projects import load_project

MODULES = """TestArch TestAssemblyWorkbench TestCAMApp TestDraft TestFemApp TestOpenSCADApp
TestPartApp TestPartDesignApp TestSketcherApp TestSpreadsheet TestTechDrawApp Document""".split()
# What an observed change of structure is called in the audit
ACTIONS = {
    "created": {"addObject", "copyObject", "importLinks", "moveObject"},
    "deleted": {"removeObject"},
    "property-added": {"addDynamicProperty", "addProperty"},
    "property-removed": {"removeDynamicProperty", "removeProperty"},
    "transaction": {"openTransaction", "commitTransaction"},
}
STRONG = ("document", "other-object", "other-structure", "structure")


def observe(module: str, out: Path, root: Path) -> None:
    home, work = out / module / "home", out / module / "work"
    for d in (home, work):
        d.mkdir(parents=True, exist_ok=True)
    env = os.environ | {
        "AUDIT_MODULE": module,
        "AUDIT_OUT": str(out / f"{module}.json"),
        "FREECAD_USER_HOME": str(home),
        "QT_QPA_PLATFORM": "offscreen",
    }
    cmd = ["nice", "pixi", "run", "--frozen", "--manifest-path", str(root / "pixi.toml")]
    cmd += [str(root / "build/release/bin/FreeCADCmd"), str(Path(__file__).with_name("observe.py"))]
    with (out / f"{module}.log").open("w") as log:
        subprocess.run(
            cmd, cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, timeout=900
        )


def compare(rows: list[dict], types: list[str], seen: list[dict]) -> str:
    effects = {t: [] for t in types}
    for r in rows:
        effects[f"{r['side']} {r['type']}"].append(r)
    py = [t[3:] for t in types if t.startswith("py ")]

    def predicted(key: str) -> list[dict] | None:
        """A Python object also runs what its C++ base type does."""
        name, _, base = key.partition("|")
        if not name.startswith("py:"):
            return effects.get("cpp " + re.sub("Python$", "", name))
        hits = [t for t in py if t == name[3:] or t.endswith("." + name[3:])]
        cpp = effects.get("cpp " + re.sub("Python$", "", base), [])
        return None if len(hits) > 1 else (effects["py " + hits[0]] if hits else []) + cpp

    recomputed, own, out = Counter(), defaultdict(set), defaultdict(set)
    for d in seen:
        recomputed.update(d["recomputed"])
        for me, what, who, _other, prop, _n in d["changes"]:
            if what == "changed" and who == "own":
                own[me].add(prop)
            elif what != "changed" or who == "other":
                out[me].add(prop if what == "changed" else what)
    known = {k: p for k in recomputed if (p := predicted(k)) is not None}

    def names(k: str, own_too: bool) -> set[str]:
        return {
            re.split(r"::|\.|->", r["what"])[-1]
            for r in known[k]
            if own_too or r["kind"] in STRONG or r["kind"] == "new-object"
        }

    hit = sum(len(own[k] & names(k, True)) for k in known)
    total = sum(len(own[k]) for k in known)
    sorts, left = Counter(), []
    for k in sorted(known):
        kinds = {r["kind"] for r in known[k]}
        for what in sorted(out[k]):
            if ACTIONS.get(what, {what}) & names(k, False):
                sort = "that very change predicted"
            elif "property-by-pointer" in kinds and what not in ACTIONS:
                sort = "only as 'some property, by pointer'"
            else:
                sort = "not predicted"
                left.append(f"  {k.removeprefix('py:')}: {what}")
            sorts[sort] += 1
    strong = {
        k for k, p in known.items() if any(r["trust"] == "sure" and r["kind"] in STRONG for r in p)
    }
    did = {k for k in known if out[k]}
    return "\n".join(
        [
            f"{sum(d['tests'][0] for d in seen)} tests, {sum(recomputed.values())} recomputes, "
            f"{len(recomputed)} object types ({len(known)} in the audit)",
            f"own properties seen to change: {hit} of {total} predicted by name",
            f"changes outside the object (type and property or action): {sorts.total()}",
            *(f"  {k}: {n}" for k, n in sorts.most_common()),
            f"types with a sure outside effect: {len(strong)}, "
            f"seen having one: {len(strong & did)}; "
            f"of the other {len(known) - len(strong)} types: {len(did - strong)}",
            "not predicted:",
            *left,
        ]
    )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("audit")
    ap.add_argument("--modules", nargs="*", default=MODULES)
    ap.add_argument("--reuse", action="store_true", help="compare with the last observations")
    a = ap.parse_args()
    base = Path(a.audit).expanduser()
    out = base / "observed"
    out.mkdir(exist_ok=True)
    if not a.reuse:
        root = Path(load_project("freecad").root).expanduser()
        with ThreadPoolExecutor(6) as pool:
            list(pool.map(lambda m: observe(m, out, root), a.modules))
    rows = [json.loads(x) for x in (base / "effects.jsonl").open()]
    seen = [json.loads((out / f"{m}.json").read_text()) for m in a.modules]
    text = compare(rows, json.loads((base / "types.json").read_text()), seen)
    (base / "check.txt").write_text(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
