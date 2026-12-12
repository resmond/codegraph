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

sys.path.insert(0, str(Path(__file__).resolve().parent))
from codegraph_schema.projects import load_project  # noqa: E402
from cpp_effects import WRITTEN, last_name  # noqa: E402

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


def compare(rows: list[dict], types: list[str], reactions: list[dict], seen: list[dict]) -> str:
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

    def base_of(key: str) -> tuple[list[str], str]:
        """(its type names in the audit: proxy, C++ type; readable name)"""
        name, _, base = key.partition("|")
        cpp = "cpp " + re.sub("Python$", "", base or name)
        hits = [t for t in py if t == name[3:] or t.endswith("." + name[3:])]
        return ([f"py {hits[0]}"] if base and len(hits) == 1 else []) + [cpp], name[-40:]

    size = defaultdict(int)  # type -> how many properties it has
    for r in reactions:
        size[f"{r['side']} {r['type']}"] = r["properties"]
    react = defaultdict(dict)  # type -> trigger -> properties the holder ends up changing
    for r in reactions:
        sets = {last_name(e["what"]) for e in r["effects"] if e["kind"] in WRITTEN}
        react[f"{r['side']} {r['type']}"][r["trigger"]] = sets | set(r["changed"])

    def reacts(holder: str, trigger: str) -> set[str]:
        """What the holder changes of itself: its proxy's and its C++ type's parts together."""
        return set().union(*(react[t].get(trigger, ()) for t in base_of(holder)[0]))

    recomputed, own, out = Counter(), defaultdict(set), defaultdict(set)
    for d in seen:
        recomputed.update(d["recomputed"])
        for me, what, who, other, prop, _n in d["changes"]:
            if what == "changed" and who == "own":
                own[me].add(prop)
            elif what != "changed" or who == "other":
                out[me].add((other, prop) if what == "changed" else ("", what))
    known = {k: p for k in recomputed if (p := predicted(k)) is not None}

    def names(k: str, own_too: bool) -> set[str]:
        return {
            last_name(r["what"])
            for r in known[k]
            if own_too or r["kind"] in STRONG or r["kind"] == "new-object"
        }

    hit = sum(len(own[k] & names(k, True)) for k in known)
    total = sum(len(own[k]) for k in known)
    sorts, left, lucky = Counter(), [], []
    for k in sorted(known):
        kinds = {r["kind"] for r in known[k]}
        for holder, what in sorted(out[k]):
            named = names(k, False)
            if ACTIONS.get(what, {what}) & named:
                sort = "set by the recompute itself, predicted"
            elif holder and "link-update" in kinds and what in reacts(holder, "shape"):
                sort = "knock-on of the changed shape, predicted"
                # a property of the holder picked at random would be in the prediction this often
                has = sum(size[t] for t in base_of(holder)[0])
                lucky.append(len(reacts(holder, "shape")) / max(has, 1))
            elif holder and any(what in reacts(holder, p) for p in named):
                sort = "knock-on of a property it set, predicted"
            elif "property-by-pointer" in kinds and what not in ACTIONS:
                sort = "only as 'some property, by pointer'"
            else:
                sort = "not predicted"
                left.append(f"  {base_of(k)[1]}: {base_of(holder)[1] if holder else ''} {what}")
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
            f"changes outside the object (type, other type, property or action): {sorts.total()}",
            *(f"  {k}: {n}" for k, n in sorts.most_common()),
            f"a random property of the same holders would count as a shape knock-on "
            f"{sum(min(x, 1) for x in lucky) / max(len(lucky), 1):.0%} of the time",
            f"types with a sure outside effect: {len(strong)}, "
            f"seen having one: {len(strong & did)}; "
            f"of the other {len(known) - len(strong)} types: {len(did - strong)}",
            "not predicted:",
            *left,
        ]
    )


def provoked(reactions: list[dict], tries: list[dict]) -> str:
    """Compare provoke.py's observations with the predicted reaction to a changed shape."""
    shape = {r["type"]: r for r in reactions if r["side"] == "cpp" and r["trigger"] == "shape"}
    refs, got = defaultdict(set), defaultdict(set)
    for t in tries:
        if t.get("changed"):  # a type for Python objects runs its base type's code
            name = re.sub("Python$", "", t["type"])
            refs[name].add(t["ref"])
            got[name] |= set(t["changed"])
    hit, missed, unseen, found, lucky = 0, Counter(), Counter(), 0, 0.0
    for name, changed in got.items():
        r = shape.get(name, {"changed": [], "effects": [], "properties": 1})
        sets = {last_name(e["what"]) for e in r["effects"] if e["kind"] in WRITTEN}
        found += len(refs[name] & set(r["changed"]))
        missed.update(f"reference {x}" for x in refs[name] - set(r["changed"]))
        extra = changed - refs[name]
        hit += len(extra & sets)
        lucky += len(extra) * min(len(sets) / r["properties"], 1)
        missed.update(extra - sets)
        unseen.update(sets - changed - set(r["changed"]))
    links, extras = sum(map(len, refs.values())), sum(len(got[n] - refs[n]) for n in got)
    return "\n".join(
        [
            f"{len(tries)} tries, {sum('error' in t for t in tries)} failed; "
            f"{len({t['type'] for t in tries})} types, {len(got)} with a reference rewritten",
            f"types predicted to react: {len(shape)}, seen: {len(shape.keys() & got)}; "
            f"seen but not predicted: {len(got.keys() - shape.keys())}",
            f"references rewritten (type, property): {found} of {links} predicted",
            f"other properties changed at once (type, property): {hit} of {extras} predicted; "
            f"picked at random, {lucky:.0f} would be",
            f"predicted but not seen: {unseen.total()}",
            "missed: " + ", ".join(f"{k} ({n})" for k, n in missed.most_common()),
            "not seen: " + ", ".join(f"{k} ({n})" for k, n in unseen.most_common()),
            "unpredicted types: " + ", ".join(sorted(got.keys() - shape.keys())),
        ]
    )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("audit")
    ap.add_argument("--modules", nargs="*", default=MODULES)
    ap.add_argument("--name", default="check.txt", help="file for the comparison")
    ap.add_argument("--reuse", action="store_true", help="compare with the last observations")
    ap.add_argument("--provoked", action="store_true", help="compare provoke.py's result instead")
    a = ap.parse_args()
    base = Path(a.audit).expanduser()
    if a.provoked:
        reactions = [json.loads(x) for x in (base / "reactions.jsonl").open()]
        text = provoked(reactions, json.loads((base / "provoked.json").read_text()))
        (base / "check-provoked.txt").write_text(text + "\n")
        print(text)
        return 0
    out = base / "observed"
    out.mkdir(exist_ok=True)
    if not a.reuse:
        root = Path(load_project("freecad").root).expanduser()
        with ThreadPoolExecutor(6) as pool:
            list(pool.map(lambda m: observe(m, out, root), a.modules))
    rows = [json.loads(x) for x in (base / "effects.jsonl").open()]
    seen = [json.loads((out / f"{m}.json").read_text()) for m in a.modules]
    reactions = [json.loads(x) for x in (base / "reactions.jsonl").open()]
    types = json.loads((base / "types.json").read_text())
    text = compare(rows, types, reactions, seen)
    (base / a.name).write_text(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
