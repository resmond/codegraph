"""Are the ledger's dates right? A Python project replayed commit by commit gives the true commit
of every fact; ledgers that see only every Nth commit have to find it from the files touched.

    uv run python experiments/revision-time/check_dates.py CLONE [--project nodegraphqt]

CLONE is a throwaway clone: it is checked out at every commit of the main line.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import tempfile
from collections import Counter
from pathlib import Path

from codegraph_extract_py import main as extract
from codegraph_history import compare as c
from codegraph_schema.projects import load_project
from codegraph_store.model import build_graph


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("clone", type=Path)
    ap.add_argument("--project", default="nodegraphqt")
    ap.add_argument("--steps", type=int, nargs="*", default=[5, 20, 60])
    a = ap.parse_args()
    root, proj = a.clone, load_project(a.project, a.clone)
    tip = c.git(root, "rev-parse", "HEAD").strip()
    log = c.git(
        root, "log", "--first-parent", "-m", "--reverse", "--format=%H", "--", *proj.python_paths
    )  # fmt: skip
    line = list(dict.fromkeys(log.split()))
    # a commit of a merged branch arrives with the merge
    arrives = {}
    for i, sha in enumerate(line):
        span = [sha] if i == 0 else [x for x, _ in c.commits_between(root, line[i - 1], sha)]
        arrives |= {x: i for x in [sha, *span] if x not in arrives}

    last: dict[int, c.Snapshot] = {}
    truth: dict[int, dict] = {n: {} for n in a.steps}  # changes since the step's last look
    score = {n: Counter() for n in a.steps}
    before = None
    for i, sha in enumerate(line):
        c.git(root, "checkout", "--quiet", "--force", sha)
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            extract(["--project", a.project, "--root", str(root), "--out", tmp])
            g = build_graph(Path(tmp), a.project, flow=False)
        now = c.Snapshot.of(g, c.RunInfo(sha, sha, ("", "same")))
        for n in a.steps:
            if before:
                for f in before.facts.keys() ^ now.facts.keys():
                    truth[n][f] = i  # the last change is the one a comparison has to find
            if i % n:
                continue
            if n in last:
                commits = c.commits_between(root, last[n].info.rev, sha)
                for e in c.compare(last[n], now, commits):
                    at = {arrives.get(s) for s in e.commits}
                    right = truth[n][e.fact] in at
                    if e.reason != "code":
                        score[n][e.reason] += 1
                    else:
                        how = "one commit" if len(at) == 1 else "several"
                        score[n][f"{how}, {'right' if right else 'wrong'}"] += 1
            last[n], truth[n] = now, {}
        before = now
    c.git(root, "checkout", "--quiet", "--force", tip)
    print(f"{len(line)} commits")
    for n, s in score.items():
        total = sum(s.values())
        told = ", ".join(f"{k} {v:,} ({v / total:.1%})" for k, v in sorted(s.items()))
        print(f"every {n} commits: {total:,} came or went: {told}")


if __name__ == "__main__":
    main()
