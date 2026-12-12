"""Rules of the structure step (``docs/plans/2026-12-11-structure-layer.md``): no database.

A **unit** is a source file with its header (``App/Feature.cpp`` + ``App/Feature.h``; one Python
file). Unit A depends on B when something in A calls, uses, reads, writes, derives from or names
something in B. From those links: the units that use each unit, and clusters (who belongs
together) with their stability. ``Structure.of`` takes anything shaped like
``codegraph_store.model.Graph``: ``files``, ``symbols``, ``py`` and ``rels``.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from statistics import mean

import networkx as nx

# How much one kind of link says that two files belong together
WEIGHTS = {
    "INHERITS": 3.0, "CALLS": 1.0, "PY_CALLS": 1.0, "REFERENCES": 1.0,
    "READS": 0.5, "WRITES": 0.5, "PY_READS": 0.5, "PY_WRITES": 0.5, "USES_TYPE": 0.5,
    "PY_INHERITS": 3.0, "PY_BASE": 3.0,
}  # fmt: skip
MIN_CLUSTER = 3  # units; a smaller group is not worth a name
LAYERS = {"Base": 0, "App": 1, "Gui": 2, "Main": 3}


def unit_of(path: str) -> str:
    return re.sub(r"\.(cpp|cxx|cc|c|h|hpp|hxx|inl|py|pyi)$", "", path)


def layer_of(path: str) -> tuple[int, str] | None:
    """(height, module) of a C++ file: Base < App < Gui < Main, and a module's App < its Gui."""
    p = path.removeprefix("src/").split("/")
    if p[0] == "Mod" and len(p) > 3 and p[2] in ("App", "Gui"):
        return (1 if p[2] == "App" else 2), f"Mod/{p[1]}"
    if len(p) > 1 and p[0] in LAYERS:
        return LAYERS[p[0]], p[0]
    return None


def _homeless(x: dict) -> bool:
    """A class only declared (``class X;``) or an alias repeated in several files
    (``typedef ... PyObject``): the file recorded for it is whichever was parsed first."""
    if x["label"] == "Class":
        return not x.get("def")
    files = {unit_of(at.rsplit(":", 1)[0]) for at in x.get("locs") or ()}
    return x["label"] == "Type" and len(files) > 1


@dataclass
class Structure:
    files: dict[str, dict]
    units: dict[str, dict] = field(default_factory=dict)  # unit -> module, lines, commits, files
    links: dict[tuple[str, str], float] = field(default_factory=dict)  # (from, to) -> weight

    @classmethod
    def of(cls, g) -> Structure:
        s = cls(g.files)
        home = {u: x.get("file") for u, x in g.symbols.items() if not _homeless(x)}
        for nodes in g.py.values():
            home |= {i: n.get("file") for i, n in nodes.items()}
        for i, n in g.py.get("PyField", {}).items():
            home[i] = home.get(n.get("cls"))
        lines = defaultdict(int)
        for x in g.symbols.values():
            if x["label"] == "Function" and x.get("def"):
                lines[x.get("file")] += x.get("lines") or 0
        for m in g.py.get("PyModule", {}).values():
            lines[m["file"]] += m.get("lines") or 0

        for path in sorted({p for p in home.values() if p and s.kept(p)}):
            f = s.files[path]
            u = s.units.setdefault(
                unit_of(path), {"module": f["module"], "lines": 0, "commits": 0, "files": []}
            )
            u["files"].append(path)
            u["lines"] += lines[path]
            u["commits"] = max(u["commits"], f.get("commits") or 0)
        weight = defaultdict(float)
        for kind, w in WEIGHTS.items():
            for r in g.rels.get(kind, ()):
                a, b = home.get(r["a"]), home.get(r["b"])
                if not a or not b:
                    continue
                a, b = unit_of(a), unit_of(b)
                if a != b and a in s.units and b in s.units:
                    weight[a, b] += w * math.log2(1 + (r.get("n") or 1))
        s.links = dict(weight)
        return s

    def kept(self, path: str) -> bool:
        """The project's own code under src/ (FreeCAD's layout; the only one checked)."""
        f = self.files.get(path)
        return bool(
            f
            and path.startswith("src/")
            and not (f.get("external") or f.get("test") or f.get("generated"))
        )

    def upward(self, g):
        """Includes and uses that go from a lower layer of FreeCAD to a higher one. The graph
        answers this with queries/starter/39; kept to check that query."""
        home = {u: x.get("file") for u, x in g.symbols.items() if not _homeless(x)}
        kept, seen = self.kept, set()
        pairs = [("INCLUDES", r["a"], r["b"]) for r in g.rels.get("INCLUDES", ())]
        pairs += [
            (k, home.get(r["a"]), home.get(r["b"])) for k in ("CALLS", "INHERITS", "USES_TYPE")
            for r in g.rels.get(k, ())
        ]  # fmt: skip
        for kind, a, b in pairs:
            if not a or not b or (kind, a, b) in seen or not kept(a) or not kept(b):
                continue
            seen.add((kind, a, b))
            la, lb = layer_of(a), layer_of(b)
            core = ("Base", "App", "Gui", "Main")
            if la and lb and (la[0] < lb[0] or (la[1] in core and lb[1] not in core)):
                yield {"kind": kind, "from": a, "to": b}

    def graph(self, module: str | None = None) -> nx.DiGraph:
        d = nx.DiGraph()
        d.add_nodes_from(u for u, x in self.units.items() if module in (None, x["module"]))
        d.add_weighted_edges_from(
            (a, b, w) for (a, b), w in self.links.items() if a in d and b in d
        )
        return d

    def clusters(self, module: str, seed: int = 1, resolution: float = 1.0) -> list[set[str]]:
        """Louvain communities. A unit everyone uses (a base class, the console) says little about
        who belongs together, so a link counts less the more units use its target."""
        d, users = self.graph(module), defaultdict(int)
        for _, b in d.edges:
            users[b] += 1
        u = nx.Graph()
        u.add_nodes_from(sorted(d.nodes))
        for a, b, x in sorted(d.edges(data=True)):
            w = math.log2(1 + x["weight"]) / math.log2(1 + users[b] + 1)
            u.add_edge(a, b, weight=w + (u[a][b]["weight"] if u.has_edge(a, b) else 0))
        return sorted(
            nx.community.louvain_communities(u, seed=seed, resolution=resolution),
            key=lambda c: (-len(c), min(c)),
        )

    def users(self) -> tuple[Counter, Counter]:
        """(units that use a unit, those of them in other modules)"""
        return (
            Counter(b for _, b in self.links),
            Counter(b for a, b in self.links if self.units[a]["module"] != self.units[b]["module"]),
        )

    def stability(self, module: str, seeds: int = 8) -> float:
        """Of the pairs one run puts together, the share another run (other seed) does too."""
        runs = []
        for seed in range(seeds):
            pairs = set()
            for c in self.clusters(module, seed=seed):
                us = sorted(c)
                pairs |= {(a, b) for i, a in enumerate(us) for b in us[i + 1 :]}
            runs.append(pairs)
        both = [(a, b) for i, a in enumerate(runs) for b in runs[i + 1 :]]
        return mean(len(a & b) / len(a | b) if a | b else 1.0 for a, b in both)


def rows(s: Structure, project: str) -> tuple[list[dict], list[dict]]:
    """What the step stores: (a row per file, a row per cluster of ``MIN_CLUSTER`` units or more).

    Every file of a unit gets the unit's values. Cluster ids are numbered anew by each run."""
    users, outside = s.users()
    cluster_of, clusters = {}, []
    for module in sorted({u["module"] for u in s.units.values()}):
        big = [c for c in s.clusters(module) if len(c) >= MIN_CLUSTER]
        stable = round(s.stability(module), 2) if big else 0.0
        for i, c in enumerate(big, 1):
            cid = f"{module}#{i}"
            cluster_of |= dict.fromkeys(c, cid)
            top = sorted(c, key=lambda u: (-users[u], u))[:5]
            clusters.append(
                {
                    "uid": f"{project}:cluster:{cid}",
                    "project": project,
                    "id": cid,
                    "module": module,
                    "size": len(c),
                    "stability": stable,
                    "top": top,
                }
            )
    files = [
        {
            "uid": f"{project}:{path}",
            "unit": name,
            "users": users[name],
            "users_outside": outside[name],
            "unit_lines": u["lines"],
            "cluster": cluster_of.get(name),
        }
        for name, u in sorted(s.units.items())
        for path in u["files"]
    ]
    return files, clusters
