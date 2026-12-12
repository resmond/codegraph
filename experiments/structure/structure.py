"""The measures the trial compared and the structure step leaves out: PageRank and betweenness
(``docs/plans/2026-12-11-structure-layer.md``). The rules themselves are in
``packages/structure`` (``codegraph_structure.rules``).
"""

from __future__ import annotations

import math

import networkx as nx
from codegraph_structure import rules
from codegraph_structure.rules import layer_of, unit_of

__all__ = ["Structure", "layer_of", "unit_of"]


class Structure(rules.Structure):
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
