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
    guard      a ``return`` from an argument check at the top (``if not x: return``)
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

from codegraph_schema.cfg import Block, Builder, Flow, Loop, analyse
from codegraph_schema.cfg import records as _records

__all__ = ["Block", "Flow", "build", "records"]

SIMPLE_COMPOUND = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


class _Builder(Builder):
    def __init__(self, fn: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        super().__init__()
        self._new("entry", "entry", fn.lineno, fn.lineno)
        last = fn.end_lineno or fn.lineno
        self._new("exit", "exit", last, last)
        params = {a.arg for a in (*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs)}
        params |= {a.arg for a in (fn.args.vararg, fn.args.kwarg) if a is not None}
        params.discard("self")
        params.discard("cls")
        self.guards: set[int] = set()  # indexes of the leading argument checks
        for i, st in enumerate(fn.body):
            if i == 0 and isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant):
                continue  # the docstring
            if not _is_guard(st, params):
                break
            self.guards.add(i)
        self.in_guard = False
        outs = self.seq(fn.body, "body", [("entry", "fall")])
        for a, kind in outs:
            self._link(a, "exit", kind)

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
            self.in_guard = p.count(".") == 1 and int(p.split(".")[1]) in self.guards
            outs = self.seq(s.body, f"{p}.body", [(b.key, "true")])
            self.in_guard = False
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
            self._link(b.key, "exit", "guard" if self.in_guard else "return")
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
        self.loops.append(Loop(h.key))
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


def _is_guard(s: ast.stmt, params: set[str]) -> bool:
    """An argument check: ``if <test of a parameter>: return [value]`` with no ``else``."""
    return (
        isinstance(s, ast.If)
        and not s.orelse
        and len(s.body) == 1
        and isinstance(s.body[0], ast.Return)
        and any(isinstance(x, ast.Name) and x.id in params for x in ast.walk(s.test))
    )


def build(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[Flow, dict[str, dict]]:
    """A function's flow, plus per block: idom, doms, pdoms, every_path, every_exit, reachable."""
    f = _Builder(fn).flow
    return f, analyse(f)


def records(fid: str, fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[dict]:
    """The ``pyblock`` and ``pyflow`` records for function ``fid``."""
    return _records(fid, _Builder(fn).flow, "py")
