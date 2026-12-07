"""Compare the dag-mutation pilot's runs: failures, cost and agreement with a reference model.

    python experiments/llm-pilot-dag/compare.py [--prompt prompt-v3] [--ref opus]
        [--date 2026-12-07] [--only disputed-v2.txt]

Reads the run directories under ~/.cache/codegraph/llm-runs/ for one date and prompt version
(v1 directories have no prompt suffix). Agreement counts only targets both runs answered.
`--only` keeps the targets a uid file lists (run.py's format), to compare a partial rerun with
the same targets of an earlier prompt.
"""

from __future__ import annotations

import argparse
import json
import statistics as st
from datetime import date
from pathlib import Path

FIELDS = ("directness", "mutates", "conditional")
RUNS = {  # label -> directory suffix after <date>-dag-mutation
    "flash": ["", "-flash-next"],
    "9b": ["-qwen3.5-9b"],
    "haiku": ["-claude-haiku-5-5"],
    "sonnet": ["-claude-sonnet-5-5"],
    "opus": ["-claude-opus-5-5"],
}


def load(path: Path) -> dict:
    out = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if line:
                r = json.loads(line)
                out[r["uid"]] = r
    return out


def norm(a: dict, k: str):
    return tuple(sorted(a.get(k) or [])) if k.startswith("mutates") else a.get(k)


def same(a: dict, b: dict, keys=FIELDS) -> bool:
    if a.get("directness") == b.get("directness") == "none":  # no change: nothing is conditional
        keys = [k for k in keys if k != "conditional"]
    return all(norm(a, k) == norm(b, k) for k in keys)


def size(r: dict) -> int:
    return r["end"] - r["line"] + 1


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--date", default=str(date.today()))
    ap.add_argument("--prompt", default="prompt-v2")
    ap.add_argument("--ref", default="opus")
    ap.add_argument("--only", type=Path, help="file of target uids to compare alone")
    args = ap.parse_args()
    base = Path.home() / ".cache/codegraph/llm-runs"
    tag = "" if args.prompt == "prompt-v1" else "-" + args.prompt
    runs = {}
    keep = set()
    if args.only:
        lines = args.only.read_text().splitlines()
        keep = {x.split()[0] for x in lines if x.strip()[:1] not in ("", "#")}
    for label, suffixes in RUNS.items():
        for sfx in suffixes:
            d = load(base / f"{args.date}-dag-mutation{sfx}{tag}" / "records.jsonl")
            if d and args.only:
                d = {u: r for u, r in d.items() if u in keep}
            if d:
                runs[label] = d
                break
    print(f"{args.prompt}: runs {', '.join(f'{k} ({len(v)})' for k, v in runs.items())}")
    print("\nmodel   n  no-answer  invalid-ev  median-out-tok  median-s  cost")
    for m, d in runs.items():
        v = list(d.values())
        na = sum(1 for r in v if not r["answer"])
        ie = sum(1 for r in v if "invalid_evidence" in r["problems"])
        cost = sum(r["metrics"].get("cost_usd", 0) for r in v)
        out = st.median(r["metrics"]["completion_tokens"] or 0 for r in v)
        wall = st.median(r["metrics"]["wall_s"] for r in v)
        print(f"{m:6} {len(v):3} {na:10} {ie:11} {out:15} {wall:9.1f}  ${cost:.2f}")

    ref = runs.get(args.ref)
    if not ref:
        return
    print(f"\nagreement with {args.ref} (both answered): dir / mutates / cond / dir+mut / all")
    for m, d in runs.items():
        if m == args.ref:
            continue
        us = [u for u in ref if u in d and ref[u]["answer"] and d[u]["answer"]]
        if not us:
            continue
        per = [sum(same(ref[u]["answer"], d[u]["answer"], (k,)) for u in us) for k in FIELDS]
        dm = sum(same(ref[u]["answer"], d[u]["answer"], ("directness", "mutates")) for u in us)
        al = sum(same(ref[u]["answer"], d[u]["answer"]) for u in us)
        n = len(us)
        via = ""
        if all("mutates_via" in ref[u]["answer"] for u in us):  # prompt v3 on
            ok = sum(same(ref[u]["answer"], d[u]["answer"], ("mutates_via",)) for u in us)
            via = f" / via {ok}"
        print(
            f"{m:6} n={n:2}: {per[0]} / {per[1]} / {per[2]} / {dm} ({100 * dm // n}%)"
            f" / {al} ({100 * al // n}%){via}"
        )
    print(f"\nby size, dir+mut agreeing with {args.ref}:")
    for lo, hi in ((0, 21), (21, 61), (61, 100000)):
        row = []
        for m, d in runs.items():
            if m == args.ref:
                continue
            us = [
                u
                for u in ref
                if u in d and ref[u]["answer"] and d[u]["answer"] and lo <= size(ref[u]) < hi
            ]
            ok = sum(same(ref[u]["answer"], d[u]["answer"], ("directness", "mutates")) for u in us)
            row.append(f"{m} {ok}/{len(us)}")
        print(f"  lines {lo}-{hi - 1 if hi < 100000 else '+'}: " + ", ".join(row))


if __name__ == "__main__":
    main()
