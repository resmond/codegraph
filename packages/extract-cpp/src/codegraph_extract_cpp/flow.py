"""Control flow inside C and C++ functions, from libclang cursors (schema 0.7).

The C++ counterpart of ``codegraph_extract_py.flow``, on the shared core
``codegraph_schema.cfg`` (blocks, edges, dominators, records): brief-2026-12-11-code-paths-and-
trace-points, step 4. libclang's Python binding has no control-flow graph, so the blocks are
built from the statement cursors. Keys are structural paths of the body (``body.3``,
``body.3.then.0``, ``body.5.body.1``, ``body.7.case.2``, ``body.9.handlers.0.body.0``), stable
under edits elsewhere in the file. A constructor's written initializer list (``: a(1), Base(x)``)
runs before its body and is one block of its own, ``init``.

libclang leaves out the parts a statement does not have (an ``if`` without ``else``, a ``for``
without a condition), so the body of a loop is its last child and an ``if`` has an ``else``
when the word ``else`` stands between its last two children in the source.

Edge kinds as in Python (``guard``, and ``raise`` for ``return NULL`` in a ``PyObject*``
function: ``codegraph_schema.cfg``), plus ``case`` (a ``switch`` to each label, and
``nomatch`` when there is no ``default``) and ``goto``. ``throw`` is a ``raise`` edge to the
handlers of the enclosing ``try`` blocks, or to exit.

Known blind spots: branching inside expressions (``&&``, ``||``, ``?:``), exceptions thrown by
calls (only a ``throw`` statement makes an edge), functions that never return (``abort``,
``[[noreturn]]``), destructors run on scope exit, statements built by macros (taken as one
statement where the macro expands to an expression; a macro that hides control flow, such as
``Q_ASSERT`` or FreeCAD's ``PY_TRY``, is not followed), ``co_await``, default member
initializers (``int n = 0;`` in the class), and constructors whose body is a ``try`` block.
"""

from __future__ import annotations

from pathlib import Path

import clang.cindex as ci
from codegraph_schema.cfg import Builder, Flow, Loop, analyse
from codegraph_schema.cfg import records as _records

K = ci.CursorKind
LOOP_KINDS = {K.FOR_STMT, K.CXX_FOR_RANGE_STMT, K.WHILE_STMT, K.DO_STMT}
_SOURCES: dict[str, bytes] = {}

__all__ = ["build", "records"]


def _kind(c: ci.Cursor):
    try:
        return c.kind
    except ValueError:  # a cursor kind this binding does not know
        return None


def _source(path: str) -> bytes:
    if path not in _SOURCES:
        if len(_SOURCES) > 200:
            _SOURCES.clear()
        try:
            _SOURCES[path] = Path(path).read_bytes()
        except OSError:
            _SOURCES[path] = b""
    return _SOURCES[path]


def _has_else(a: ci.Cursor, b: ci.Cursor) -> bool:
    """Whether the keyword ``else`` stands between cursors ``a`` and ``b`` in the source."""
    f = a.extent.end.file
    if f is None:
        return False
    gap = _source(f.name)[a.extent.end.offset : b.extent.start.offset]
    return b"else" in gap


def _initializers(fn: ci.Cursor, body: ci.Cursor) -> list[ci.Cursor]:
    """The cursors of a constructor's written initializer list, in source order: those between
    its parameters and its body (libclang has no cursor for the list or for one initializer)."""
    kind = _kind(fn)
    if kind != K.CONSTRUCTOR:
        cls = fn.semantic_parent  # a constructor template is a FUNCTION_TEMPLATE
        if kind != K.FUNCTION_TEMPLATE or cls is None or not cls.spelling:
            return []
        if fn.spelling.split("<")[0] != cls.spelling:
            return []
    start = fn.location.offset
    kids = []
    for c in fn.get_children():
        if _kind(c) == K.PARM_DECL:
            start = max(start, c.extent.end.offset)
        else:
            kids.append(c)
    stop = body.extent.start.offset
    return [c for c in kids if start < c.extent.start.offset < stop]


def _count_initializers(parts: list[ci.Cursor]) -> int:
    """Members and bases named in the list; a base's qualified name is several references."""
    base_ref = (K.NAMESPACE_REF, K.TEMPLATE_REF, K.TYPE_REF)
    n, in_base = 0, False
    for c in parts:
        is_base = _kind(c) in base_ref
        n += _kind(c) == K.MEMBER_REF or (is_base and not in_base)
        in_base = is_base
    return max(n, 1)


def _lines(c: ci.Cursor) -> tuple[int, int]:
    return c.extent.start.line, c.extent.end.line


class _Builder(Builder):
    def __init__(self, fn: ci.Cursor, body: ci.Cursor) -> None:
        super().__init__()
        self.labels: dict[str, str] = {}
        self.gotos: list[tuple[str, str]] = []
        self.switches: list[list[tuple[str, str]]] = []  # break targets of enclosing switches
        self.breakable: list[str] = []  # "loop" or "switch", innermost last
        self.in_guard = False  # inside the then-branch of an argument check at the top
        self.py_api = "PyObject" in (fn.result_type.spelling or "") and "*" in (
            fn.result_type.spelling or ""
        )
        first, last = _lines(fn)
        self._new("entry", "entry", first, first)
        self._new("exit", "exit", last, last)
        stmts = list(body.get_children())
        self.guards = set()  # indexes of the leading argument checks
        for i, st in enumerate(stmts):
            if not _is_guard(st):
                break
            self.guards.add(i)
        preds = [("entry", "fall")]
        inits = _initializers(fn, body)
        if inits:
            b = self._header("init", inits, preds)
            b.stmts = _count_initializers(inits)
            preds = [(b.key, "fall")]
        outs = self.seq(stmts, "body", preds)
        for a, kind in outs:
            self._link(a, "exit", kind)
        for a, label in self.gotos:
            self._link(a, self.labels.get(label, "exit"), "goto")

    def seq(self, stmts: list[ci.Cursor], path: str, preds):
        for i, s in enumerate(stmts):
            preds = self.stmt(s, f"{path}.{i}", preds)
        return preds

    def body(self, s: ci.Cursor, path: str, preds):
        """A compound statement's children, or a single statement, under ``path``."""
        if _kind(s) == K.COMPOUND_STMT:
            return self.seq(list(s.get_children()), path, preds)
        return self.stmt(s, f"{path}.0", preds)

    def _header(self, key: str, parts: list[ci.Cursor], preds, kind: str = "code"):
        """A block ending in a test or a loop header: the open block if it may take it."""
        if kind == "code":
            b = self._code(key, preds)
        else:
            self._close()
            b = self._new(key, kind)
            for a, k in preds:
                self._link(a, b.key, k)
        for i, p in enumerate(parts):
            first, last = _lines(p)
            b.take(first, last, stmt=i == 0)
        self._close()
        return b

    def stmt(self, s: ci.Cursor, p: str, preds):
        kind = _kind(s)
        ch = list(s.get_children())
        if kind == K.COMPOUND_STMT:
            return self.seq(ch, f"{p}.body", preds) if ch else preds
        if kind == K.IF_STMT and len(ch) >= 2:
            has_else = len(ch) >= 3 and _has_else(ch[-2], ch[-1])
            then, other = (ch[-2], ch[-1]) if has_else else (ch[-1], None)
            head = ch[: len(ch) - (2 if has_else else 1)] or [s]
            b = self._header(p, head, preds)
            guard = p.count(".") == 1 and int(p.split(".")[1]) in self.guards
            self.in_guard = guard
            outs = self.body(then, f"{p}.then", [(b.key, "true")])
            self.in_guard = False
            self._close()
            if other is not None:
                outs += self.body(other, f"{p}.else", [(b.key, "false")])
                self._close()
            else:
                outs.append((b.key, "false"))
            return outs
        if kind in LOOP_KINDS and ch:
            return self._loop(s, kind, ch, p, preds)
        if kind == K.SWITCH_STMT and ch:
            return self._switch(ch, p, preds)
        if kind == K.CXX_TRY_STMT and ch:
            return self._try(ch, p, preds)
        if kind in (K.CASE_STMT, K.DEFAULT_STMT):  # a label outside a switch body's top level
            return self.stmt(ch[-1], f"{p}.sub", preds) if ch else preds
        if kind == K.LABEL_STMT:
            self._close()
            b = self._code(p, preds)
            self.labels[s.spelling] = b.key
            return self.stmt(ch[0], f"{p}.sub", [(b.key, "fall")]) if ch else [(b.key, "fall")]
        # simple statements
        b = self._code(p, preds)
        b.take(*_lines(s))
        if kind == K.RETURN_STMT:
            if self.py_api and _returns_null(s):
                kind_out = "raise"  # the Python C API: NULL means an exception is set
            else:
                kind_out = "guard" if self.in_guard else "return"
            self._link(b.key, "exit", kind_out)
        elif kind == K.CXX_THROW_EXPR:
            for h in self.handlers[-1] if self.handlers else ["exit"]:
                self._link(b.key, h, "raise")
        elif kind == K.BREAK_STMT and self.breakable:
            if self.breakable[-1] == "loop" and self.loops:
                self.loops[-1].breaks.append((b.key, "break"))
            elif self.switches:
                self.switches[-1].append((b.key, "break"))
        elif kind == K.CONTINUE_STMT and self.loops:
            self._link(b.key, self.loops[-1].header, "continue")
        elif kind == K.GOTO_STMT:
            ref = s.referenced
            self.gotos.append((b.key, ref.spelling if ref is not None else ""))
        else:
            return [(b.key, "fall")]
        self._close()
        return []

    def _loop(self, s: ci.Cursor, kind, ch: list[ci.Cursor], p: str, preds):
        body = ch[0] if kind == K.DO_STMT else ch[-1]
        head_parts = ch[1:] if kind == K.DO_STMT else ch[:-1]
        if kind == K.DO_STMT:  # the body runs first, the test comes after it
            self._close()
            start = self._new(f"{p}.body.start")
            for a, k in preds:
                self._link(a, start.key, k)
            start.take(*_lines(s), stmt=False)
            loop = Loop(f"{p}.test")
            self.loops.append(loop)
            self.breakable.append("loop")
            outs = self.body(body, f"{p}.body", [(start.key, "fall")])
            self._close()
            test = self._new(loop.header, "loop")
            for part in head_parts or [s]:
                test.take(*_lines(part), stmt=False)
            for a, k in outs:
                self._link(a, test.key, k)
            self._link(test.key, start.key, "back")
            self.loops.pop()
            self.breakable.pop()
            self._close()
            return [(test.key, "false"), *loop.breaks]
        endless = (kind == K.FOR_STMT and not _for_has_test(s, ch)) or (
            kind == K.WHILE_STMT and _always_true(ch[0])
        )
        h = self._header(p, head_parts or [s], preds, kind="loop")
        loop = Loop(h.key)
        self.loops.append(loop)
        self.breakable.append("loop")
        into, out = ("loop", "done") if kind == K.CXX_FOR_RANGE_STMT else ("true", "false")
        outs = self.body(body, f"{p}.body", [(h.key, into)])
        for a, _k in outs:
            self._link(a, h.key, "back")
        self.loops.pop()
        self.breakable.pop()
        self._close()
        return ([] if endless else [(h.key, out)]) + loop.breaks

    def _switch(self, ch: list[ci.Cursor], p: str, preds):
        h = self._header(p, ch[:-1] or ch, preds)
        self.switches.append([])
        self.breakable.append("switch")
        body = ch[-1]
        stmts = list(body.get_children()) if _kind(body) == K.COMPOUND_STMT else [body]
        outs: list[tuple[str, str]] = []
        has_default = False
        for j, s in enumerate(stmts):
            key = f"{p}.case.{j}"
            node = s
            labels = []
            while _kind(node) in (K.CASE_STMT, K.DEFAULT_STMT):  # case 1: case 2: ...
                labels.append(node)
                has_default |= _kind(node) == K.DEFAULT_STMT
                kids = list(node.get_children())
                node = kids[-1] if kids else None
                if node is None:
                    break
            if labels:
                self._close()
                b = self._new(key)
                self._link(h.key, b.key, "case")
                for a, k in outs:  # fall through from the case before
                    self._link(a, b.key, k)
                b.take(labels[0].extent.start.line, labels[0].extent.start.line, stmt=False)
                outs = [(b.key, "fall")]
                if node is not None:
                    outs = self.stmt(node, f"{key}.0", outs)
            else:
                outs = self.stmt(s, key, outs)
        breaks = self.switches.pop()
        self.breakable.pop()
        self._close()
        rest = [] if has_default else [(h.key, "nomatch")]
        return outs + breaks + rest

    def _try(self, ch: list[ci.Cursor], p: str, preds):
        body, catches = ch[0], [c for c in ch[1:] if _kind(c) == K.CXX_CATCH_STMT]
        self._close()
        hkeys = []
        for i, c in enumerate(catches):
            hb = self._new(f"{p}.handlers.{i}", "handler")
            hb.take(*_lines(c), stmt=False)
            hb.end = hb.line
            hkeys.append(hb.key)
        before = set(self.flow.blocks)
        if hkeys:
            self.handlers.append(hkeys)
        outs = self.body(body, f"{p}.body", preds)
        self._close()
        if hkeys:
            self.handlers.pop()
            linked = {(a, b) for a, b, _ in self.flow.edges}
            for k in [k for k in self.flow.blocks if k not in before and k not in hkeys]:
                for h in hkeys:
                    if (k, h) not in linked:
                        self._link(k, h, "except")
        for i, c in enumerate(catches):
            kids = list(c.get_children())
            if kids:
                outs += self.body(kids[-1], f"{p}.handlers.{i}.body", [(hkeys[i], "fall")])
            else:
                outs.append((hkeys[i], "fall"))
            self._close()
        return outs


def _for_has_test(s: ci.Cursor, ch: list[ci.Cursor]) -> bool:
    """``for (;;)`` has no test: no text between the two semicolons of its header."""
    f = s.extent.start.file
    if f is None:
        return True
    src = _source(f.name)
    a = s.extent.start.offset
    end = ch[-1].extent.start.offset if ch else s.extent.end.offset
    header = src[a:end]
    i = header.find(b"(")
    parts = header[i + 1 :].split(b";")
    return len(parts) < 3 or bool(parts[1].strip())


def _strip(c: ci.Cursor | None) -> ci.Cursor | None:
    while c is not None and _kind(c) in (
        K.UNEXPOSED_EXPR,
        K.PAREN_EXPR,
        K.CSTYLE_CAST_EXPR,
        K.CXX_STATIC_CAST_EXPR,
    ):
        c = next(iter(c.get_children()), None)
    return c


def _returns_null(ret: ci.Cursor) -> bool:
    """``return nullptr;``, ``return NULL;``, ``return 0;``."""
    v = _strip(next(iter(ret.get_children()), None))
    if v is None:
        return False
    k = _kind(v)
    if k in (K.CXX_NULL_PTR_LITERAL_EXPR, K.GNU_NULL_EXPR):
        return True
    if k == K.INTEGER_LITERAL:
        return [t.spelling for t in v.get_tokens()] == ["0"]
    return False


def _is_guard(s: ci.Cursor) -> bool:
    """An argument check: ``if (<test of a parameter>) return [value];`` with no ``else``."""
    if _kind(s) != K.IF_STMT:
        return False
    ch = list(s.get_children())
    if len(ch) != 2:  # an else, or an init statement
        return False
    cond, then = ch
    if _kind(then) == K.COMPOUND_STMT:
        kids = list(then.get_children())
        if len(kids) != 1:
            return False
        then = kids[0]
    if _kind(then) != K.RETURN_STMT:
        return False
    return any(
        _kind(x) == K.DECL_REF_EXPR
        and x.referenced is not None
        and _kind(x.referenced) == K.PARM_DECL
        for x in cond.walk_preorder()
    )


def _always_true(cond: ci.Cursor) -> bool:
    """``while (true)``, ``while (1)``."""
    f = cond.extent.start.file
    if f is None:
        return False
    text = _source(f.name)[cond.extent.start.offset : cond.extent.end.offset].strip()
    return text in (b"true", b"1")


def build(fn: ci.Cursor) -> tuple[Flow, dict[str, dict]] | None:
    """A function definition's flow and block properties; None without a body."""
    body = next((c for c in fn.get_children() if _kind(c) == K.COMPOUND_STMT), None)
    if body is None:
        return None
    f = _Builder(fn, body).flow
    return f, analyse(f)


def records(fid: str, fn: ci.Cursor) -> list[dict]:
    """The ``cppblock`` and ``cppflow`` records for function ``fid`` (its USR)."""
    body = next((c for c in fn.get_children() if _kind(c) == K.COMPOUND_STMT), None)
    if body is None:
        return []
    return _records(fid, _Builder(fn, body).flow, "cpp")
