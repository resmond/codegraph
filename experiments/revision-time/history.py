"""Revision time over a whole history, for a Python-only project: every fact with the commits it
holds for (brief-2026-12-11-revision-time, steps 1 and 3 without a database).

    uv run python experiments/revision-time/history.py CLONE OUT.json [--project nodegraphqt]

CLONE is a throwaway clone (it is checked out at every commit of the main line that touches the
project's Python). Each commit is extracted and compared with the one before: facts no longer
there are closed, new ones opened. Then, for every call in today's code, the commit found this way
is compared with what git alone answers, without any stored history:

  blame     the commit that last touched the line of the call
  pickaxe   the last commit that changed how often the called name occurs in the file
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

from codegraph_extract_py import main as extract
from codegraph_schema.projects import load_project
from codegraph_store.model import build_graph
from measure import snapshot


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, check=True
    ).stdout


def replay(root: Path, project: str, commits: list[str]):
    """(open facts -> index of the commit that began them, closed [(fact, from, to)], last graph)"""
    began: dict[tuple, int] = {}
    closed, g, changed = [], None, Counter()
    before: dict[tuple, tuple] = {}
    for i, c in enumerate(commits):
        git(root, "checkout", "--quiet", "--force", c)
        with tempfile.TemporaryDirectory() as tmp:
            extract(["--project", project, "--root", str(root), "--out", tmp])
            g = build_graph(Path(tmp), project, flow=True)
        now = {(kind, *k): v for kind, fs in snapshot(g, c).facts.items() for k, v in fs.items()}
        for f in before.keys() - now.keys():
            closed.append((f, began.pop(f), i))
        for f in now.keys() - before.keys():
            began[f] = i
        for f in now.keys() & before.keys():
            changed["said"] += now[f][0] != before[f][0]
            changed["place"] += now[f][0] == before[f][0] and now[f][1] != before[f][1]
        before = now
    return began, closed, g, changed


def from_git(root: Path, path: str, line: int, name: str) -> tuple[str, str]:
    blame = git(root, "blame", "-w", "--first-parent", "-l", "-s", f"-L{line},{line}", "--", path)
    axe = git(
        root, "log", "--first-parent", "-m", "-1", "--format=%H", f"-S{name}", "--", path
    )  # fmt: skip
    return blame.split()[0].lstrip("^"), axe.strip()


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("clone", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--project", default="nodegraphqt")
    ap.add_argument("--last", type=int, default=0, help="only the last N commits")
    a = ap.parse_args()
    proj, tip, t = load_project(a.project, a.clone), git(a.clone, "rev-parse", "HEAD").strip(), 0
    commits = git(
        a.clone, "log", "--first-parent", "-m", "--reverse", "--format=%H", "--", *proj.python_paths
    ).split()
    commits = list(dict.fromkeys(commits))[-a.last :]
    t = time.time()
    began, closed, g, changed = replay(a.clone, a.project, commits)
    took = time.time() - t
    git(a.clone, "checkout", "--quiet", "--force", tip)

    flow = ("BasicBlock", "-NEXT-", "-INTO-", "-FLOW_CONTAINS-", "-FLOW_READS-", "-FLOW_WRITES-")
    out = {"commits": len(commits), "seconds": round(took), "changed": changed}
    for part, keep in (("facts", lambda k: k not in flow), ("flow", lambda k: k in flow)):
        opened, ended = [f for f in began if keep(f[0])], [c for c in closed if keep(c[0][0])]
        lives = Counter(f for f, _, _ in ended) + Counter(opened)
        out[part] = {
            "open": len(opened), "closed": len(ended),
            "more than one life": sum(n > 1 for n in lives.values()),
            "closed within 1 commit": sum(to - frm == 1 for _, frm, to in ended),
        }  # fmt: skip

    score = defaultdict(Counter)
    at = {c: i for i, c in enumerate(commits)}
    for r in g.rels["PY_CALLS"]:
        path, line, _ = min(r["sites"], key=lambda s: int(s.split(":")[1])).split(":")
        name = re.sub(r"\W", "", r["b"].rsplit(".", 1)[-1])
        true = began["-PY_CALLS-", r["a"], r["b"], r.get("kind", "")]
        for how, got in zip(("blame", "pickaxe"), from_git(a.clone, path, int(line), name)):  # noqa: B905
            i = at.get(got)
            word = (
                "unknown"
                if i is None
                else "same"
                if i == true
                else "later"
                if i > true
                else "earlier"
            )  # noqa: E501
            score[how][word] += 1
    out["git alone, for today's calls"] = score
    a.out.write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
