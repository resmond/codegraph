"""Label dag-mutation targets from an extract run with C++ control flow (no database, no model).

    uv run python experiments/static-dag/flow_label.py <extract run> [--files 'src/Mod/*/App/']
        [--out ~/.cache/codegraph/llm-runs/<date>-dag-mutation-flow-<name>] [--score <ref run>]

The extract run is a cg-extract-cpp output directory whose TUs carry control flow for the
target files (the profile's [flow] cpp_paths, or --flow-path). Targets are the pilot's: project
functions in those files, not test code, that call a mutation primitive (KIND_OF). The answer
follows classify.py's rules, except `conditional`: "always" when no valid path from entry to
exit avoids every block that calls a primitive (raising exits and argument-check returns do not
count; starter query 31). These are the cheap labels for the distilled-classifier brief (step 1):
gate them with cg-check-results, keep the hand-checked gold set out of training.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import date
from fnmatch import fnmatch
from pathlib import Path

from codegraph_store.model import _block_at, _spans, build_graph

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "llm-pilot-dag"))
from run import KIND_OF  # noqa: E402  the pilot's primitives

VALID_SKIP = {"raise", "guard"}


def matches(path: str, pattern: str) -> bool:
    return fnmatch(path, f"{pattern}*") if "*" in pattern else path.startswith(pattern)


def label(run: Path, files: str) -> list[dict]:
    g = build_graph(run, "freecad")
    syms = g.symbols
    prim = {u for u, s in syms.items() if s.get("qname") in KIND_OF}
    calls = defaultdict(list)  # caller -> CALLS rows
    for r in g.rels["CALLS"]:
        calls[r["a"]].append(r)
    reach2: dict[str, set[str]] = {}

    def reached(f: str) -> set[str]:  # primitives f reaches within 1..2 calls
        if f not in reach2:
            one = {r["b"] for r in calls.get(f, [])}
            two = {r["b"] for x in one for r in calls.get(x, [])}
            reach2[f] = (one | two) & prim
        return reach2[f]

    succ: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for r in g.rels["NEXT"]:
        succ[r["a"]].append((r["b"], r["kind"]))
    fns = {b["fn"] for b in g.blocks.values()}
    spans = _spans(g, fns)
    rev = g.run.get("rev", "")
    out = []
    for c, rows in calls.items():
        s = syms.get(c)
        if not s or s.get("test") or not matches(s.get("file", ""), files):
            continue
        direct_rows = [r for r in rows if r["b"] in prim]
        if not direct_rows:
            continue
        direct = sorted({KIND_OF[syms[r["b"]]["qname"]] for r in direct_rows})
        via = sorted(
            {KIND_OF[syms[p]["qname"]] for r in rows if r["b"] not in prim for p in reached(r["b"])}
            - set(direct)
        )
        if s.get("kind") in ("CONSTRUCTOR", "DESTRUCTOR"):
            answer = {
                "mutates": [],
                "mutates_via": [],
                "directness": "none",
                "conditional": "always",
            }
            facts = {"rule": "constructor or destructor"}
        else:
            if c not in spans:
                continue  # no flow for this function: not labelled here
            lines = [
                int(site.rsplit(":", 2)[1])
                for r in direct_rows
                for site in r.get("sites", [])
                if site.rsplit(":", 2)[0] == s.get("file")
            ]
            blocks = {b for ln in lines if (b := _block_at(spans[c], ln))}
            seen, todo = set(), [f"{c}#entry"]
            while todo:
                n = todo.pop()
                if n in seen or n in blocks:
                    continue
                seen.add(n)
                todo += [b for b, k in succ.get(n, []) if k not in VALID_SKIP]
            always = f"{c}#exit" not in seen
            answer = {
                "mutates": direct,
                "mutates_via": via,
                "directness": "direct",
                "conditional": "always" if always else "some-paths",
            }
            facts = {
                "call_lines": sorted(set(lines)),
                "blocks": sorted(b.split("#")[-1] for b in blocks),
            }
        out.append(
            {
                "uid": f"freecad:{c}",
                "qname": s.get("qname"),
                "file": s.get("file"),
                "line": s.get("line"),
                "end": s.get("end"),
                "answer": answer,
                "facts": facts,
                "provenance": {
                    "job": "dag-mutation",
                    "route": "static-flow",
                    "revision": rev,
                    "tool": "experiments/static-dag/flow_label.py",
                },
            }
        )
    return sorted(out, key=lambda r: (r["file"] or "", r["line"] or 0))


def score(mine: list[dict], ref_run: Path) -> str:
    ref = {json.loads(x)["uid"]: json.loads(x) for x in (ref_run / "records.jsonl").open()}
    agree, n = Counter(), 0
    for r in mine:
        o = (ref.get(r["uid"]) or {}).get("answer")
        if not o:
            continue
        n += 1
        for k in ("directness", "mutates", "mutates_via", "conditional"):
            a, b = r["answer"].get(k), o.get(k)
            agree[k] += (sorted(a) == sorted(b or [])) if isinstance(a, list) else a == b
        agree["first three"] += all(
            (sorted(r["answer"][k]) == sorted(o.get(k) or []))
            if k == "mutates"
            else r["answer"][k] == o.get(k)
            for k in ("directness", "mutates", "conditional")
        )
    return f"{n} targets in the reference: " + ", ".join(f"{k} {v}" for k, v in agree.items())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("run", help="cg-extract-cpp output with control flow for the targets")
    ap.add_argument("--files", default="src/App/", help="target files: a path or a pattern")
    ap.add_argument(
        "--out", help="results run directory (default: llm-runs/<date>-dag-mutation-flow)"
    )
    ap.add_argument("--score", help="a reference results run to score against (e.g. Opus v4)")
    a = ap.parse_args()
    recs = label(Path(a.run).expanduser(), a.files)
    name = a.files.strip("/").replace("/", "-").replace("*", "x")
    out = Path(
        a.out
        or Path.home() / ".cache/codegraph/llm-runs" / f"{date.today()}-dag-mutation-flow-{name}"
    ).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    with (out / "records.jsonl").open("w") as fh:
        for r in recs:
            fh.write(json.dumps(r) + "\n")
    kinds = Counter(r["answer"]["conditional"] for r in recs)
    print(f"{len(recs)} targets -> {out / 'records.jsonl'} ({dict(kinds)})")
    if a.score:
        print(score(recs, Path(a.score).expanduser()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
