"""Control flow inside Python functions: basic blocks and the edges between them (schema 0.6).

One function -> its blocks and edges, from ``ast`` alone (brief-2026-12-11-code-paths-and-
trace-points, level 2). A **block** is a run of statements that always execute together; it ends
where flow can split or join. Each function has an ``entry`` and an ``exit`` block with no
statements; every other block is keyed by the structural path of its first statement in the
function (``body.2``, ``body.1.orelse.0``, ``body.3.handlers.0``), so an edit elsewhere in the
file leaves the keys alone (ready for revision time: brief-2026-12-11-revision-time).

Edge kinds:
    fall       straight on (also: the implicit return at the end of the body)
    true/false an ``if`` / ``while`` test
    loop/done  a ``for`` loop: into the body / exhausted
    back       end of a loop body back to its header
    break, continue, return, raise
    except     from any block of a ``try`` body to each of its handlers
    case/nomatch  a ``match`` statement: into a case / no case matched

Per block: ``kind`` (entry, exit, code, loop for a loop header, handler for an ``except``),
``line`` / ``end`` (the lines of its statements and of the test or header it ends with),
``stmts``, ``idom`` (the immediate dominator: the last block every path from entry passes before
this one), ``every_path`` (on every path from entry to a normal exit: return or falling off the
end) and ``every_exit`` (on every path to any exit, raising ones included).

Known blind spots: branching inside expressions (``and``/``or``, ``x if c else y``,
comprehensions), exceptions from ``assert`` and from any statement outside a ``try``, a ``with``
block suppressing an exception, ``return`` / ``break`` inside ``try`` reaching a ``finally``
(the edge goes straight to its target), and generators' suspension points.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field

SIMPLE_COMPOUND = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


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

    def succ(self, key: str, skip: tuple[str, ...] = ()) -> list[str]:
        return [b for a, b, k in self.edges if a == key and k not in skip]

    def pred(self, key: str, skip: tuple[str, ...] = ()) -> list[str]:
        return [a for a, b, k in self.edges if b == key and k not in skip]


@dataclass
class _Loop:
    header: str
    breaks: list[tuple[str, str]] = field(default_factory=list)


class _Builder:
    def __init__(self, fn: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self.flow = Flow()
        self.open: Block | None = None  # the block taking simple statements, if any
        self.loops: list[_Loop] = []
        self.handlers: list[list[str]] = []  # per enclosing try: its handler blocks
        self._new("entry", "entry", fn.lineno, fn.lineno)
        last = fn.end_lineno or fn.lineno
        self._new("exit", "exit", last, last)
        outs = self.seq(fn.body, "body", [("entry", "fall")])
        for a, kind in outs:
            self._link(a, "exit", kind)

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

    # ---- statements -----------------------------------------------------------------------
    def seq(self, body: list[ast.stmt], path: str, preds: list[tuple[str, str]]):
        for i, s in enumerate(body):
            preds = self.stmt(s, f"{path}.{i}", preds)
        return preds

    def stmt(self, s: ast.stmt, p: str, preds: list[tuple[str, str]]):
        end = s.end_lineno or s.lineno
        if isinstance(s, ast.If):
            b = self._code(p, preds)
            b.take(s.lineno, s.test.end_lineno or s.lineno)
            self._close()
            outs = self.seq(s.body, f"{p}.body", [(b.key, "true")])
            self._close()
            if s.orelse:
                outs += self.seq(s.orelse, f"{p}.orelse", [(b.key, "false")])
            else:
                outs.append((b.key, "false"))
            self._close()
            return outs
        if isinstance(s, (ast.While, ast.For, ast.AsyncFor)):
            return self._loop(s, p, preds)
        if isinstance(s, (ast.Try, ast.TryStar)):
            return self._try(s, p, preds)
        if isinstance(s, (ast.With, ast.AsyncWith)):
            b = self._code(p, preds)
            last = max((i.context_expr.end_lineno or s.lineno) for i in s.items)
            b.take(s.lineno, last)
            return self.seq(s.body, f"{p}.body", [(b.key, "fall")])
        if isinstance(s, ast.Match):
            b = self._code(p, preds)
            b.take(s.lineno, s.subject.end_lineno or s.lineno)
            self._close()
            outs: list[tuple[str, str]] = []
            total = False
            for i, case in enumerate(s.cases):
                outs += self.seq(case.body, f"{p}.cases.{i}.body", [(b.key, "case")])
                self._close()
                pat = case.pattern
                if case.guard is None and isinstance(pat, ast.MatchAs) and pat.pattern is None:
                    total = True
            if not total:
                outs.append((b.key, "nomatch"))
            return outs
        # simple statements (a nested def or class is one statement here)
        b = self._code(p, preds)
        decorators = getattr(s, "decorator_list", None)  # run before the def, in this block
        b.take(min([s.lineno] + [d.lineno for d in decorators or []]), end)
        if isinstance(s, ast.Return):
            self._link(b.key, "exit", "return")
        elif isinstance(s, ast.Raise):
            for h in self.handlers[-1] if self.handlers else ["exit"]:
                self._link(b.key, h, "raise")
        elif isinstance(s, ast.Break) and self.loops:
            self.loops[-1].breaks.append((b.key, "break"))
        elif isinstance(s, ast.Continue) and self.loops:
            self._link(b.key, self.loops[-1].header, "continue")
        else:
            return [(b.key, "fall")]
        self._close()
        return []

    def _loop(self, s, p: str, preds: list[tuple[str, str]]):
        self._close()
        if isinstance(s, ast.While):
            head_end, enter, leave = s.test.end_lineno, "true", "false"
            endless = isinstance(s.test, ast.Constant) and bool(s.test.value)
        else:
            head_end, enter, leave = s.iter.end_lineno, "loop", "done"
            endless = False
        h = self._new(p, "loop", s.lineno, head_end or s.lineno)
        for a, kind in preds:
            self._link(a, h.key, kind)
        self.loops.append(_Loop(h.key))
        outs = self.seq(s.body, f"{p}.body", [(h.key, enter)])
        loop = self.loops.pop()
        self._close()
        for a, _kind in outs:
            self._link(a, h.key, "back")
        exits = loop.breaks
        if not endless:
            if s.orelse:
                exits = self.seq(s.orelse, f"{p}.orelse", [(h.key, leave)]) + exits
            else:
                exits = [(h.key, leave), *exits]
        self._close()
        return exits

    def _try(self, s, p: str, preds: list[tuple[str, str]]):
        self._close()
        handlers = []
        for i, hd in enumerate(s.handlers):
            last = hd.type.end_lineno if hd.type is not None else hd.lineno
            handlers.append(self._new(f"{p}.handlers.{i}", "handler", hd.lineno, last or hd.lineno))
        before = set(self.flow.blocks)
        if handlers:
            self.handlers.append([h.key for h in handlers])
        outs = self.seq(s.body, f"{p}.body", preds)
        if handlers:
            self.handlers.pop()
        self._close()
        linked = {(a, b) for a, b, _k in self.flow.edges}
        for k in [k for k in self.flow.blocks if k not in before]:
            for h in handlers:
                if (k, h.key) not in linked:  # a raise already goes there
                    self._link(k, h.key, "except")
        if s.orelse:
            outs = self.seq(s.orelse, f"{p}.orelse", outs)
            self._close()
        for i, (hd, h) in enumerate(zip(s.handlers, handlers, strict=True)):
            outs += self.seq(hd.body, f"{p}.handlers.{i}.body", [(h.key, "fall")])
            self._close()
        if s.finalbody:
            outs = self.seq(s.finalbody, f"{p}.finalbody", outs)
            self._close()
        return outs


# ---- dominators ---------------------------------------------------------------------------
def _dominators(nodes: list[str], start: str, preds) -> dict[str, str | None]:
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
    return _dominators(list(f.blocks), "exit", lambda n: f.succ(n, skip))


def _on_every_path(ipdom: dict[str, str | None]) -> set[str]:
    """Blocks every path from entry to exit passes through: the post-dominators of entry."""
    if "entry" not in ipdom:
        return set()  # entry cannot reach exit (e.g. ``while True`` without break)
    return {"entry", *_chain(ipdom, "entry")}


def build(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[Flow, dict[str, dict]]:
    """A function's flow, plus per block: idom, doms (every block on every path from entry to
    it), pdoms (every block on every normal path from it to exit), every_path, every_exit."""
    f = _Builder(fn).flow
    idom = _dominators(list(f.blocks), "entry", f.pred)
    ipdom = _post_dominators(f, ("raise",))
    normal = _on_every_path(ipdom)
    every = _on_every_path(_post_dominators(f, ()))
    props = {
        k: {
            "idom": idom.get(k),
            "doms": _chain(idom, k) if k in idom else [],
            "pdoms": _chain(ipdom, k) if k in ipdom else [],
            "every_path": k in normal,
            "every_exit": k in every,
            "reachable": k in idom,
        }
        for k in f.blocks
    }
    return f, props


def records(fid: str, fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[dict]:
    """The ``pyblock`` and ``pyflow`` records for function ``fid``."""
    f, props = build(fn)
    out: list[dict] = []
    for k, b in f.blocks.items():
        p = props[k]
        out.append(
            {
                "t": "pyblock",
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
                "every_exit": p["every_exit"],
                "reachable": p["reachable"],
            }
        )
    seen = set()
    for a, b, kind in f.edges:
        if (a, b, kind) in seen:
            continue
        seen.add((a, b, kind))
        out.append({"t": "pyflow", "a": f"{fid}#{a}", "b": f"{fid}#{b}", "kind": kind})
    return out
