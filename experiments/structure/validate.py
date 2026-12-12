"""Check the structure trial against git history, which it does not use.

1. Clusters: do files that change together fall in one cluster, more than the folders say and
   more than chance (the same cluster sizes, shuffled)? Pairs of one unit (.h/.cpp) do not count.
2. Rank: which measure finds the files that later commits fix? Everything the measures know of
   history ends at the cut; fixes are commits after it with "fix" in the subject. The code's
   links are today's, so this favours the structural measures slightly.
"""

from __future__ import annotations

import random
import re
import subprocess
from collections import Counter, defaultdict
from statistics import mean

import networkx as nx
from structure import Structure, unit_of


def pairs_together(s: Structure, g, least: int = 3) -> set[tuple[str, str]]:
    out = set()
    for r in g.rels["CO_CHANGED"]:
        a, b = sorted((unit_of(r["a"]), unit_of(r["b"])))
        if r["n"] >= least and a != b and a in s.units and b in s.units:
            if s.units[a]["module"] == s.units[b]["module"]:
                out.add((a, b))
    return out


def share(pairs, group: dict[str, object]) -> float:
    return mean(group[a] == group[b] for a, b in pairs) if pairs else 0.0


def check_clusters(s: Structure, g, modules: list[str], resolution: float = 1.0) -> list[dict]:
    together, rows, rng = pairs_together(s, g), [], random.Random(1)
    for m in modules:
        pairs = [p for p in together if s.units[p[0]]["module"] == m]
        cs = s.clusters(m, resolution=resolution)
        group = {u: i for i, c in enumerate(cs) for u in c}
        folder = {u: u.rsplit("/", 1)[0] for u in group}

        def chance(of, pairs=pairs, rng=rng):
            names, got = sorted(of), []
            for _ in range(30):
                values = [of[n] for n in names]
                rng.shuffle(values)
                got.append(share(pairs, dict(zip(names, values, strict=True))))
            return mean(got)

        linked = {tuple(sorted(e)) for e in s.graph(m).edges}
        hidden = [p for p in pairs if p not in linked]  # changed together, no link between them
        rows.append(
            {
                "module": m, "units": len(group), "clusters": sum(len(c) > 2 for c in cs),
                "pairs": len(pairs), "cluster": share(pairs, group), "chance": chance(group),
                "folder": share(pairs, folder), "folder_chance": chance(folder),
                "unlinked": len(hidden), "unlinked_cluster": share(hidden, group),
            }
        )  # fmt: skip
    return rows


def history(root, cut: str) -> tuple[Counter, Counter]:
    """(commits per unit before the cut, fixing commits per unit after it)"""
    before, after = Counter(), Counter()
    log = subprocess.run(
        ["git", "-C", str(root), "log", "--no-merges", "--format=%x01%cs%x02%s", "--name-only",
         "HEAD", "--", "src"], capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    for commit in log.split("\x01")[1:]:
        head, _, names = commit.partition("\n")
        day, _, subject = head.partition("\x02")
        units = {unit_of(n) for n in names.split("\n") if n}
        if len(units) > 30:  # reformatting, licence headers
            continue
        if day < cut:
            before.update(units)
        elif re.search(r"\bfix", subject, re.I):
            after.update(units)
    return before, after


def check_rank(s: Structure, root, cut: str, top: int = 100) -> dict[str, float]:
    before, after = history(root, cut)
    rank, bridge = s.rank(), s.bridges()
    users = Counter(b for _, b in s.links)
    ms = {
        "lines of code": {u: x["lines"] for u, x in s.units.items()},
        "commits before": {u: before[u] for u in s.units},
        "direct users": {u: users[u] for u in s.units},
        "rank": rank,
        "bridges": bridge,
        "bridges x commits": {u: bridge[u] * before[u] for u in s.units},
        "direct users x commits": {u: users[u] * before[u] for u in s.units},
        "lines x commits": {u: s.units[u]["lines"] * before[u] for u in s.units},
    }
    fixes = sum(after[u] for u in s.units)
    best = sum(sorted((after[u] for u in s.units), reverse=True)[:top]) / fixes
    out = {"any files": top / len(s.units), "best possible": best, "fixes": fixes}
    for name, m in ms.items():
        first = sorted(m, key=lambda u: (-m[u], u))[:top]
        out[name] = sum(after[u] for u in first) / fixes
    return out


def cycles(s: Structure) -> list[list[str]]:
    """Modules that need each other, by the links between their files."""
    d, n = nx.DiGraph(), defaultdict(int)
    for a, b in s.links:
        ma, mb = s.units[a]["module"], s.units[b]["module"]
        if ma != mb:
            n[ma, mb] += 1
    d.add_edges_from(n)
    return [sorted(c) for c in nx.strongly_connected_components(d) if len(c) > 1]


def within_folders(s: Structure, g, modules: list[str]) -> tuple[int, float, float]:
    """Only pairs in one folder: (pairs, share in one cluster, the same for any two files of
    those folders, weighted alike). What clusters say that folders do not."""
    together, hits, usual = pairs_together(s, g), [], []
    for m in modules:
        group = {u: i for i, c in enumerate(s.clusters(m)) for u in c}
        folders = defaultdict(list)
        for u in group:
            folders[u.rsplit("/", 1)[0]].append(u)
        same = {}
        for f, us in folders.items():
            sizes = Counter(group[u] for u in us).values()
            if len(us) > 1:
                same[f] = sum(n * (n - 1) for n in sizes) / (len(us) * (len(us) - 1))
        for a, b in together:
            f = a.rsplit("/", 1)[0]
            if a in group and b in group and f == b.rsplit("/", 1)[0]:
                hits.append(group[a] == group[b])
                usual.append(same[f])
    return len(hits), mean(hits), mean(usual)


def stability(s: Structure, module: str, seeds: int = 8) -> float:
    """Of the pairs one run puts together, the share another run (other seed) does too."""
    runs = []
    for seed in range(seeds):
        group = {u: i for i, c in enumerate(s.clusters(module, seed=seed)) for u in c}
        us = sorted(group)
        runs.append({(a, b) for i, a in enumerate(us) for b in us[i + 1 :] if group[a] == group[b]})
    return mean(len(a & b) / len(a | b) for i, a in enumerate(runs) for b in runs[i + 1 :])
