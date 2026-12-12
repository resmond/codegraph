"""How much of a project's graph changes between two runs (brief-2026-12-11-revision-time, step 1).

    uv run python experiments/revision-time/measure.py RUN RUN [RUN ...] [--project P] [--json OUT]

Runs are folders, or names under ~/.cache/codegraph/runs, oldest first; each is compared with the
one before. No database. Between two runs a fact can:

  appear / go    the node (usr, path, id) or link (type, from, to) is in one run only
  change         it is in both, and something it says differs (signature, complexity, count)
  move           it is in both, and only its place in a file or a git counter differs

Facts that appeared or went are then matched to commits: how many of the commits between the two
revisions touch the file the fact is written in. One commit: we know when it happened.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from codegraph_store.model import Graph, build_graph

RUNS = Path("~/.cache/codegraph/runs").expanduser()
# where a fact is, or a counter that grows with every commit: no statement about the code
PLACE = {"line", "end", "locs", "sites"}
PLACE |= {"commits", "added", "deleted", "first", "last", "authors", "top_authors"}
IGNORE = {"a", "b", "la", "lb", "usr", "path", "id", "parse_s"}  # identity, and a timing
LINK_PLACE = PLACE | {"lines"}  # on a link, `lines` are line numbers; on a node, a size
# a static, a local or an unnamed declaration: clang puts its file offset in the USR
OFFSET = re.compile(r"@(\d+)(?=@|$)")


@dataclass
class Snapshot:
    rev: str
    facts: dict[str, dict[tuple, tuple[int, int]]] = field(default_factory=dict)  # kind -> key ->
    homes: dict[tuple, str] = field(default_factory=dict)  # fact -> the file it is written in


def _prints(row: dict, place: set[str]) -> tuple[int, int]:
    said = tuple(sorted((k, repr(v)) for k, v in row.items() if k not in place | IGNORE))
    where = tuple(sorted((k, repr(v)) for k, v in row.items() if k in place))
    return hash(said), hash(where)


def snapshot(g: Graph, rev: str) -> Snapshot:
    s = Snapshot(rev)
    home: dict[str, str | None] = {u: x.get("file") for u, x in g.symbols.items()}
    nodes = {"File": g.files, "External": g.externals, **g.py}
    labels: dict[str, dict] = defaultdict(dict)
    for usr, x in g.symbols.items():
        labels[x["label"]][usr] = x
    nodes |= labels
    for kind in ("PyModule", "PyClass", "PyFunc"):
        home |= {i: n.get("file") for i, n in g.py[kind].items()}
    home |= {i: home.get(n.get("cls")) for i, n in g.py["PyField"].items()}
    home |= {p: p for p in g.files}
    if g.blocks:
        nodes["BasicBlock"] = g.blocks
        home |= {i: home.get(b["fn"]) for i, b in g.blocks.items()}
    for kind, rows in nodes.items():
        s.facts[kind] = {(k,): _prints(x, PLACE) for k, x in rows.items()}
    for kind, rows in g.rels.items():
        if kind == "CO_CHANGED":  # counted from the commits, not a fact of one revision
            continue
        # NEXT may join two blocks twice, by different kinds
        s.facts[f"-{kind}-"] = {
            (r["a"], r["b"], r.get("kind", "")): _prints(r, LINK_PLACE) for r in rows
        }
    s.homes = home
    return s


def commits_between(root: Path, old: str, new: str) -> list[set[str]]:
    """The files of each commit (merges left out) in ``old..new``."""
    out = subprocess.run(
        ["git", "-C", str(root), "log", "--no-merges", "--no-renames", "--format=%x01",
         "--name-only", f"{old}..{new}"], capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    return [set(c.split()) for c in out.split("\x01")[1:]]


def without_offset(key: tuple) -> tuple:
    return tuple(OFFSET.sub("@", k) for k in key)


def compare(old: Snapshot, new: Snapshot, commits: list[set[str]]) -> dict:
    touched = Counter(f for c in commits for f in c)
    kinds, dated, examples = {}, Counter(), defaultdict(list)
    for kind in sorted(set(old.facts) & set(new.facts)):  # an older run may lack a kind
        a, b = old.facts[kind], new.facts[kind]
        gone, came = a.keys() - b.keys(), b.keys() - a.keys()
        both = [(a[k], b[k]) for k in a.keys() & b.keys()]
        changed = sum(x[0] != y[0] for x, y in both)
        moved = sum(x[0] == y[0] and x[1] != y[1] for x, y in both)
        # gone and back under another file offset: the same declaration, moved
        renamed = sum(
            (Counter(map(without_offset, gone)) & Counter(map(without_offset, came))).values()
        )
        kinds[kind] = {
            "old": len(a), "new": len(b), "came": len(came), "gone": len(gone),
            "changed": changed, "moved": moved, "renamed": renamed,
        }  # fmt: skip
        for keys, snap in ((came, new), (gone, old)):
            for k in keys:
                if kind == "External":  # comes and goes with the links to it
                    continue
                path = snap.homes.get(k[0])
                n = touched[path] if path else None
                how = "outside" if n is None else "none" if n == 0 else "one" if n == 1 else "more"
                dated[how] += 1
                if how == "none" and len(examples[kind]) < 5:
                    examples[kind].append([k, path])
    return {
        "old": old.rev, "new": new.rev, "commits": len(commits), "kinds": kinds,
        "dated": dict(dated), "undated": dict(examples),
    }  # fmt: skip


def total(kinds: dict, links: bool) -> Counter:
    t = Counter()
    for k, row in kinds.items():
        if k.startswith("-") == links:
            t.update(row)
    return t


def show(r: dict, per_kind: bool) -> str:
    out = [f"{r['old']} -> {r['new']}: {r['commits']} commits"]
    head = ("old", "came", "gone", "renamed", "changed", "moved")
    out.append("  " + f"{'':<20}" + "".join(f"{h:>10}" for h in head))
    rows = [("nodes", total(r["kinds"], False)), ("links", total(r["kinds"], True))]
    if per_kind:
        rows += sorted(r["kinds"].items())
    for name, row in rows:
        out.append("  " + f"{name:<20}" + "".join(f"{row[h]:>10,}" for h in head))
    n = sum(r["dated"].values()) or 1
    shares = ", ".join(f"{k} {v / n:.0%}" for k, v in sorted(r["dated"].items()))
    out.append(f"  commits touching the file of a fact that came or went: {shares}")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--project", default="freecad")
    ap.add_argument("--no-flow", action="store_true", help="leave control flow out")
    ap.add_argument("--per-kind", action="store_true")
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()
    before, results, life = None, [], defaultdict(list)
    for i, name in enumerate(a.runs):
        run = Path(name).expanduser()
        run = run if run.is_dir() else RUNS / name
        g = build_graph(run, a.project, False if a.no_flow else None)
        rev = re.search(r"g?([0-9a-f]{7,40})$", g.run["rev"])
        now = snapshot(g, rev[1] if rev else g.run["rev"])
        root = g.project.root
        del g
        for kind, facts in now.facts.items():
            for k in facts:
                life[kind, k].append(i)
        if before:
            r = compare(before, now, commits_between(root, before.rev, now.rev))
            results.append(r)
            print(show(r, a.per_kind), flush=True)
        before = now
    # a fact that goes and comes back: either really, or the extractor did not see it once
    gaps = Counter(k[0] for k, at in life.items() if at[-1] - at[0] + 1 != len(at))
    print(f"facts with a gap over the {len(a.runs)} runs: {sum(gaps.values()):,} {dict(gaps)}")
    if a.json:
        a.json.write_text(json.dumps({"pairs": results, "gaps": gaps}, indent=1))


if __name__ == "__main__":
    main()
