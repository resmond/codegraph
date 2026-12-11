"""Control-flow graphs of functions, any language: blocks, edges, dominators and the fact
records (schema 0.6; C++ since 0.7).

A language's builder (``codegraph_extract_py.flow`` for Python, ``codegraph_extract_cpp.flow``
for C++) subclasses ``Builder``: it makes an ``entry`` and an ``exit`` block, adds code blocks
keyed by the structural path of their first statement, and links them with edge kinds (fall,
true, false, loop, done, back, break, continue, return, raise, except, case, nomatch, goto).
Two more kinds mark exits that are not the function doing its job: ``raise`` (an exception;
in C++ also ``return NULL`` from a ``PyObject*`` function, which is how the Python C API
raises) and ``guard`` (a ``return`` from an argument check at the top of the function,
``if (!obj) return;``).

``analyse`` adds per block ``idom``, ``doms``, ``pdoms``, ``every_path``, ``every_valid_path``
(``every_path`` with guard returns not counted), ``every_exit`` and
``reachable``; ``records`` writes them as ``<prefix>block`` / ``<prefix>flow`` records.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field


@dataclass
class Block:
    key: str
    kind: str = "code"
    line: int = 0
    end: int = 0
    stmts: int = 0

    def take(self, first: int, last: int, stmt: bool = True) -> None:
        self.line = min(self.line, first) if self.line else first
        self.end = max(self.end, last)
        self.stmts += stmt


@dataclass
class Flow:
    """A function's blocks (by key, in creation order) and edges (src key, dst key, kind)."""

    blocks: dict[str, Block] = field(default_factory=dict)
    edges: list[tuple[str, str, str]] = field(default_factory=list)

    def _adjacency(self) -> tuple[dict, dict]:
        if getattr(self, "_adj_n", -1) != len(self.edges):
            out, inc = defaultdict(list), defaultdict(list)
            for a, b, k in self.edges:
                out[a].append((b, k))
                inc[b].append((a, k))
            self._adj, self._adj_n = (out, inc), len(self.edges)
        return self._adj

    def succ(self, key: str, skip: tuple[str, ...] = ()) -> list[str]:
        return [b for b, k in self._adjacency()[0].get(key, ()) if k not in skip]

    def pred(self, key: str, skip: tuple[str, ...] = ()) -> list[str]:
        return [a for a, k in self._adjacency()[1].get(key, ()) if k not in skip]


@dataclass
class Loop:
    header: str
    breaks: list[tuple[str, str]] = field(default_factory=list)


class Builder:
    """Shared state of a builder: the flow, the open block, enclosing loops and handlers."""

    def __init__(self) -> None:
        self.flow = Flow()
        self.open: Block | None = None  # the block taking simple statements, if any
        self.loops: list[Loop] = []
        self.handlers: list[list[str]] = []  # per enclosing try: its handler blocks

    # ---- blocks and edges ---------------------------------------------------------------
    def _new(self, key: str, kind: str = "code", line: int = 0, end: int = 0) -> Block:
        while key in self.flow.blocks:  # an open block already starts at this statement
            key += "'"
        b = Block(key, kind, line, end)
        self.flow.blocks[key] = b
        return b

    def _link(self, a: str, b: str, kind: str) -> None:
        self.flow.edges.append((a, b, kind))

    def _code(self, key: str, preds: list[tuple[str, str]]) -> Block:
        """The block a simple statement goes into: the open one, or a new one after ``preds``."""
        if self.open is not None and preds == [(self.open.key, "fall")]:
            return self.open
        b = self._new(key)
        for a, kind in preds:
            self._link(a, b.key, kind)
        self.open = b
        return b

    def _close(self) -> None:
        self.open = None


# ---- dominators ---------------------------------------------------------------------------
def dominators(nodes: list[str], start: str, preds) -> dict[str, str | None]:
    """Immediate dominators (Cooper, Harvey, Kennedy: "A simple, fast dominance algorithm"),
    for the nodes reachable from ``start``; ``preds(n)`` lists n's predecessors."""
    order: list[str] = []
    seen = {start}
    succ: dict[str, list[str]] = {n: [] for n in nodes}
    for n in nodes:
        for q in preds(n):
            if q in succ:
                succ[q].append(n)

    def dfs(n: str) -> None:  # post-order, iterative
        stack = [(n, iter(succ[n]))]
        while stack:
            node, it = stack[-1]
            nxt = next((m for m in it if m not in seen), None)
            if nxt is None:
                order.append(node)
                stack.pop()
            else:
                seen.add(nxt)
                stack.append((nxt, iter(succ[nxt])))

    dfs(start)
    rpo = order[::-1]
    index = {n: i for i, n in enumerate(rpo)}
    idom: dict[str, str | None] = {start: start}

    def meet(a: str, b: str) -> str:
        while a != b:
            while index[a] > index[b]:
                a = idom[a]  # type: ignore[assignment]
            while index[b] > index[a]:
                b = idom[b]  # type: ignore[assignment]
        return a

    changed = True
    while changed:
        changed = False
        for n in rpo[1:]:
            ps = [q for q in preds(n) if q in idom]
            if not ps:
                continue
            new = ps[0]
            for q in ps[1:]:
                new = meet(q, new)
            if idom.get(n) != new:
                idom[n] = new
                changed = True
    idom[start] = None
    return idom


def _chain(tree: dict[str, str | None], n: str) -> list[str]:
    """The strict ancestors of ``n`` in a dominator tree, nearest first."""
    out, n = [], tree.get(n)
    while n is not None:
        out.append(n)
        n = tree.get(n)
    return out


def _post_dominators(f: Flow, skip: tuple[str, ...]) -> dict[str, str | None]:
    """Immediate post-dominators towards exit, ignoring edges of kinds ``skip``; blocks that
    cannot reach exit that way are missing."""
    return dominators(list(f.blocks), "exit", lambda n: f.succ(n, skip))


def _on_every_path(ipdom: dict[str, str | None]) -> set[str]:
    """Blocks every path from entry to exit passes through: the post-dominators of entry."""
    if "entry" not in ipdom:
        return set()  # entry cannot reach exit (e.g. ``while True`` without break)
    return {"entry", *_chain(ipdom, "entry")}


def analyse(f: Flow) -> dict[str, dict]:
    """A function's flow, plus per block: idom, doms (every block on every path from entry to
    it), pdoms (every block on every normal path from it to exit), every_path, every_exit."""
    idom = dominators(list(f.blocks), "entry", f.pred)
    ipdom = _post_dominators(f, ("raise",))
    normal = _on_every_path(ipdom)
    every = _on_every_path(_post_dominators(f, ()))
    valid = _on_every_path(_post_dominators(f, ("raise", "guard")))
    props = {
        k: {
            "idom": idom.get(k),
            "doms": _chain(idom, k) if k in idom else [],
            "pdoms": _chain(ipdom, k) if k in ipdom else [],
            "every_path": k in normal,
            "every_valid_path": k in valid,
            "every_exit": k in every,
            "reachable": k in idom,
        }
        for k in f.blocks
    }
    return props


def records(fid: str, f: Flow, prefix: str = "py") -> list[dict]:
    """The ``<prefix>block`` and ``<prefix>flow`` records for function ``fid``."""
    props = analyse(f)
    out: list[dict] = []
    for k, b in f.blocks.items():
        p = props[k]
        out.append(
            {
                "t": f"{prefix}block",
                "id": f"{fid}#{k}",
                "fn": fid,
                "key": k,
                "kind": b.kind,
                "line": b.line,
                "end": b.end,
                "stmts": b.stmts,
                "idom": f"{fid}#{p['idom']}" if p["idom"] else None,
                "doms": p["doms"],
                "pdoms": p["pdoms"],
                "every_path": p["every_path"],
                "every_valid_path": p["every_valid_path"],
                "every_exit": p["every_exit"],
                "reachable": p["reachable"],
            }
        )
    seen = set()
    for a, b, kind in f.edges:
        if (a, b, kind) in seen:
            continue
        seen.add((a, b, kind))
        out.append({"t": f"{prefix}flow", "a": f"{fid}#{a}", "b": f"{fid}#{b}", "kind": kind})
    return out
