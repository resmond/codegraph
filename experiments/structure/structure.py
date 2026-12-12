"""Structure layer, trial (results: ``docs/plans/2026-12-11-structure-layer.md``).

Pure rules over a ``Graph`` (``codegraph_store.model.build_graph``): no database, no model.

A **unit** is a source file with its header (``App/Feature.cpp`` + ``App/Feature.h``; one Python
file). Unit A depends on B when something in A calls, uses, reads, writes, derives from or names
something in B. From those links: rank (who is depended on), bridges (who lies between), clusters
(who belongs together), and links that go up a layer.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from dataclasses import dataclass, field

import networkx as nx

# How much one kind of link says that two files belong together
WEIGHTS = {
    "INHERITS": 3.0, "CALLS": 1.0, "PY_CALLS": 1.0, "REFERENCES": 1.0,
    "READS": 0.5, "WRITES": 0.5, "PY_READS": 0.5, "PY_WRITES": 0.5, "USES_TYPE": 0.5,
    "PY_INHERITS": 3.0, "PY_BASE": 3.0,
}  # fmt: skip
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
    upward: list[dict] = field(default_factory=list)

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

        def kept(path):
            f = s.files.get(path)
            return (
                f
                and path.startswith("src/")
                and not (f["external"] or f.get("test") or f.get("generated"))
            )

        for path in sorted({p for p in home.values() if p and kept(p)}):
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
        s.upward = list(s._upward(g, home, kept))
        return s

    @staticmethod
    def _upward(g, home, kept):
        """Includes and uses that go from a lower layer to a higher one."""
        seen = set()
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

    def rank(self, module: str | None = None) -> dict[str, float]:
        """PageRank along "depends on": high when much of the code rests on it."""
        d = self.graph(module)
        e = nx.DiGraph()
        e.add_nodes_from(sorted(d.nodes))
        e.add_weighted_edges_from(
            (a, b, math.log2(1 + x["weight"])) for a, b, x in sorted(d.edges(data=True))
        )
        return nx.pagerank(e)

    def bridges(self, module: str | None = None, samples: int = 400) -> dict[str, float]:
        d = self.graph(module)
        k = None if len(d) <= samples else samples
        return nx.betweenness_centrality(d, k=k, seed=1)
