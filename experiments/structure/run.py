"""Structure trial over one extracted run: report and checks.

    uv run --with networkx --with scipy python experiments/structure/run.py <run dir> \\
        [--project freecad] [--module Mod/Part] [--out DIR] [--check]
"""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from codegraph_schema.projects import load_project
from codegraph_store.model import build_graph
from structure import Structure
from validate import check_clusters, check_rank, cycles, stability, within_folders


def report(s: Structure, module: str) -> str:
    short = f"src/{module}/"
    users = Counter(b for _, b in s.links)
    outside = Counter(b for a, b in s.links if s.units[a]["module"] != s.units[b]["module"])
    rank, bridge = s.rank(module), s.bridges(module)
    place = {u: i for i, u in enumerate(sorted(rank, key=rank.get, reverse=True), 1)}
    mine = sorted(rank, key=lambda u: (-users[u], u))
    out = [f"# Structure of {module}", "", "## Top 50 by number of files that use it", ""]
    out += ["| # | File | Used by | from other modules | Rank | Commits | Lines in functions |"]
    out += ["|---|---|---|---|---|---|---|"]
    for i, u in enumerate(mine[:50], 1):
        x = s.units[u]
        out.append(
            f"| {i} | {u.removeprefix(short)} | {users[u]} | {outside[u]} | {place[u]} "
            f"| {x['commits']} | {x['lines']} |"
        )
    out += ["", "## Files most paths pass through (bridges)", ""]
    for u in sorted(bridge, key=bridge.get, reverse=True)[:15]:
        out.append(f"- {u.removeprefix(short)} ({bridge[u]:.4f})")
    out += ["", "## Clusters (three files or more), most used first", ""]
    for i, c in enumerate([c for c in s.clusters(module) if len(c) > 2], 1):
        names = [u.removeprefix(short) for u in sorted(c, key=lambda u: (-users[u], u))]
        more = f" and {len(names) - 12} more" if len(names) > 12 else ""
        out.append(f"{i}. **{len(c)} files:** {', '.join(names[:12])}{more}")
    up = sorted({(r["from"], r["to"]) for r in s.upward})
    out += ["", f"## Links up a layer, whole project: {len(up)}", ""]
    out += [f"- {a} -> {b}" for a, b in up]
    out += ["", "## Modules that need each other", ""]
    out += [f"- {', '.join(c)}" for c in cycles(s)]
    return "\n".join(out) + "\n"


def checks(s: Structure, g, root: Path, cuts: list[str]) -> str:
    sizes = Counter(x["module"] for x in s.units.values())
    modules = [m for m, n in sizes.most_common() if n >= 40]
    rows = check_clusters(s, g, modules)
    total = sum(r["pairs"] for r in rows)
    out = [f"{len(s.units)} units, {len(s.links)} links", f"{total} pairs changed together"]
    for k in ("cluster", "chance", "folder", "folder_chance"):
        out.append(f"  {k}: {sum(r[k] * r['pairs'] for r in rows) / total:.1%}")
    n, hit, usual = within_folders(s, g, modules)
    out.append(f"pairs in one folder: {n}; in one cluster {hit:.1%}, any two files {usual:.1%}")
    out.append("stability: " + ", ".join(f"{m} {stability(s, m):.2f}" for m in modules))
    for cut in cuts:
        out.append(f"fixes after {cut} in the first 100 files by:")
        out += [f"  {k}: {v:.1%}" for k, v in check_rank(s, root, cut).items() if k != "fixes"]
    return "\n".join(out) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("run")
    ap.add_argument("--project", default="freecad")
    ap.add_argument("--module", default="Mod/Part")
    ap.add_argument("--out", default="~/.cache/codegraph/reports/structure")
    ap.add_argument("--check", action="store_true", help="compare with git history (minutes)")
    ap.add_argument("--cut", nargs="*", default=["2026-06-01", "2025-12-01"])
    a = ap.parse_args()
    out = Path(a.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    g = build_graph(Path(a.run).expanduser(), a.project)
    s = Structure.of(g)
    path = out / f"{a.module.replace('/', '-')}.md"
    path.write_text(report(s, a.module))
    print(path)
    if a.check:
        text = checks(s, g, Path(load_project(a.project).root).expanduser(), a.cut)
        (out / "checks.txt").write_text(text)
        print(text)


if __name__ == "__main__":
    main()
