"""Walk one translation unit and emit fact records for the project's own code.

Only cursors located in project files are walked (Boost, Qt, OpenCASCADE and the standard
library are skipped; calls into them are still recorded as edges to their USRs). Headers that
this worker process already walked are skipped too; the loader dedupes across workers.

Schema 0.5 adds the facts that boundaries are built from (docs/boundaries.md):
- ``edge refs``: a function or a variable's initialiser refers to a function without calling it
  (``&Module::makeBox``, a callback, a function-pointer table entry);
- ``callarg``: a call with a string literal, an enum constant or a function among its arguments
  (``add_varargs_method("makeBox", &Module::makeBox, ...)``, ``StatusBits.set(Touch)``);
- ``init``: a namespace-scope variable initialised with a brace list that holds strings or
  functions (``PyMethodDef``, ``PyMemberDef`` with ``offsetof`` field paths, ``PyModuleDef``).
- ``ret``: a function returns a string literal (``std::string name() const { return "cube"; }``),
  the names a program writes out (OpenSCAD's CSG node names).

Schema 0.7 adds state access: ``edge writes`` and ``edge reads`` from a function to a field
(``FIELD_DECL``) or a namespace- or class-scope variable of the project that its body writes or
reads. A write has an ``op``: ``assign`` (``=``, or a class's ``operator=``), ``compound``
(``+=`` ...), ``incdec`` (``++`` / ``--``), ``init`` (a constructor's member initialiser),
``call`` (a non-const method called on a field held by value: ``_list.push_back(x)``) and
``part`` (a member of a field held by value is written: ``in.x = 2`` writes ``x`` and is a
``part`` write of ``in``). Every other use is a read. Writes through a pointer field
(``_link->touch()``) change what it points to, not the field: they are reads of the field.

Also 0.7: ``cppblock`` / ``cppflow`` records, a function's control flow (``flow.py``), for
functions in files under the profile's ``[flow] cpp_paths`` (or ``cg-extract-cpp --flow-path``).
"""

from __future__ import annotations

import ctypes
import time
from collections import Counter, defaultdict
from fnmatch import fnmatch
from pathlib import Path

import clang.cindex as ci
from codegraph_schema import JsonlWriter

from . import flow
from .toolchain import Toolchain

K = ci.CursorKind

FUNCTION_KINDS = {
    K.FUNCTION_DECL,
    K.FUNCTION_TEMPLATE,
    K.CXX_METHOD,
    K.CONSTRUCTOR,
    K.DESTRUCTOR,
    K.CONVERSION_FUNCTION,
}
CLASS_KINDS = {
    K.CLASS_DECL,
    K.STRUCT_DECL,
    K.UNION_DECL,
    K.CLASS_TEMPLATE,
    K.CLASS_TEMPLATE_PARTIAL_SPECIALIZATION,
}
SYMBOL_KINDS = (
    FUNCTION_KINDS
    | CLASS_KINDS
    | {K.NAMESPACE, K.ENUM_DECL, K.FIELD_DECL, K.TYPEDEF_DECL, K.TYPE_ALIAS_DECL, K.VAR_DECL}
)
BRANCH_KINDS = {
    K.IF_STMT,
    K.FOR_STMT,
    K.CXX_FOR_RANGE_STMT,
    K.WHILE_STMT,
    K.DO_STMT,
    K.CASE_STMT,
    K.CONDITIONAL_OPERATOR,
    K.CXX_CATCH_STMT,
}
SCOPE_KINDS = {K.NAMESPACE, K.TRANSLATION_UNIT} | CLASS_KINDS
ASSIGN_OPERATORS = {
    "operator" + o for o in ("=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>=")
}
_WRAPPERS = {K.UNEXPOSED_EXPR, K.PAREN_EXPR}
ACCESS_OPERATORS = {"operator[]", "operator*", "operator->", "operator()"}


def _strip(c: ci.Cursor | None) -> ci.Cursor | None:
    while c is not None and _kind(c) in _WRAPPERS:
        c = next(iter(c.get_children()), None)
    return c


def _subscript(c: ci.Cursor) -> bool:
    """``a[i]``: a built-in subscript, or a call of a class's ``operator[]``."""
    k = _kind(c)
    if k == K.ARRAY_SUBSCRIPT_EXPR:
        return True
    return k == K.CALL_EXPR and c.referenced is not None and c.referenced.spelling == "operator[]"


ACCESS = {
    ci.AccessSpecifier.PUBLIC: "public",
    ci.AccessSpecifier.PROTECTED: "protected",
    ci.AccessSpecifier.PRIVATE: "private",
}


def _kind(c: ci.Cursor):
    try:
        return c.kind
    except ValueError:  # a cursor kind newer than these bindings
        return None


def _qname(c: ci.Cursor) -> str:
    parts = []
    p = c
    while p is not None and _kind(p) not in (None, K.TRANSLATION_UNIT):
        if p.spelling:
            parts.append(p.spelling)
        p = p.semantic_parent
    return "::".join(reversed(parts))


MAX_SITES = 200  # call positions kept per (caller, callee) edge; ``n`` still counts all calls
MAX_STR = 200  # characters kept of a string literal in callarg / init records
MAX_ROWS = 2000  # rows kept of one initialiser table
_OVR: dict = {}
# Wrappers looked through to reach the value of an argument or an initialiser element.
_THROUGH = {
    K.UNEXPOSED_EXPR,
    K.PAREN_EXPR,
    K.CSTYLE_CAST_EXPR,
    K.CXX_STATIC_CAST_EXPR,
    K.CXX_REINTERPRET_CAST_EXPR,
    K.CXX_CONST_CAST_EXPR,
    K.CXX_FUNCTIONAL_CAST_EXPR,
    K.UNARY_OPERATOR,
}
_NOT_VALUE = {K.TYPE_REF, K.TEMPLATE_REF, K.NAMESPACE_REF}


def _str(spelling: str) -> str:
    """A C/C++ string literal's text: prefix and quotes removed, simple escapes decoded."""
    import ast

    i = spelling.find('"')
    body = spelling[i:] if i >= 0 else spelling
    try:
        text = ast.literal_eval(body)
        if not isinstance(text, str):
            text = body.strip('"')
    except (ValueError, SyntaxError):
        text = body.strip('"')
    return text[:MAX_STR]


def _value(c: ci.Cursor) -> dict | None:
    """What an argument or initialiser element is, when it is a key a boundary can join on:
    {"s": text} a string literal, {"enum": qname} an enum constant, {"fn": usr, "name": qname}
    a function, {"var": usr, "name": qname} a variable (e.g. a method table named in a
    PyTypeObject), {"field": usr, "path": "a.b.c"} an offsetof field path. None otherwise.
    A designated initialiser element (``.tp_name = "Part.Shape"``) adds {"at": "tp_name"}."""
    for _ in range(8):
        kind = _kind(c)
        kids = list(c.get_children())
        if (
            kind == K.UNEXPOSED_EXPR
            and len(kids) == 2
            and _kind(kids[0]) == K.MEMBER_REF
            and _kind(kids[1]) != K.MEMBER_REF
        ):  # .field = value
            v = _value(kids[1])
            return v | {"at": kids[0].spelling} if v else None
        if kind == K.STRING_LITERAL:
            return {"s": _str(c.spelling)}
        if kind == K.CALL_EXPR:
            inner = _implicit_conversion(c)  # Builtins::init("cube", ...) takes a std::string
            if inner is None:
                return None
            c = inner
            continue
        if kind in (K.DECL_REF_EXPR, K.MEMBER_REF_EXPR):
            ref = c.referenced
            rk = _kind(ref) if ref is not None else None
            if rk == K.ENUM_CONSTANT_DECL:
                return {"enum": _qname(ref)}
            if rk in FUNCTION_KINDS and ref.get_usr():
                return {"fn": ref.get_usr(), "name": _qname(ref)}
            if rk == K.VAR_DECL and ref.get_usr() and _named_table(ref):
                return {"var": ref.get_usr(), "name": _qname(ref)}
            return None
        children = [ch for ch in c.get_children() if _kind(ch) not in _NOT_VALUE]
        fields = [ch for ch in c.get_children() if _kind(ch) == K.MEMBER_REF]
        if fields and len(fields) == len(children):  # offsetof(Struct, a.b.c)
            last = fields[-1].referenced
            return {
                "field": last.get_usr() if last is not None else "",
                "path": ".".join(f.spelling or "?" for f in fields),
            }
        if kind not in _THROUGH or len(children) != 1:
            return None
        c = children[0]
    return None


def _implicit_conversion(c: ci.Cursor) -> ci.Cursor | None:
    """For a constructor call that spans exactly its first argument (an implicit conversion,
    e.g. "text" -> std::string, other arguments defaulted), that argument; None otherwise."""
    ref = c.referenced
    if ref is None or _kind(ref) != K.CONSTRUCTOR:
        return None
    try:
        raw = [a for a in c.get_arguments() if a is not None]
    except Exception:
        return None
    if not raw:
        return None
    a, x = raw[0].extent, c.extent
    if (a.start.offset, a.end.offset) == (x.start.offset, x.end.offset):
        return raw[0]
    return None


def _named_table(var: ci.Cursor) -> bool:
    """A variable worth naming in a record: namespace or class scope, or a function's static
    (a method table); not a local or a parameter."""
    parent = var.semantic_parent
    return (
        parent is None
        or _kind(parent) not in FUNCTION_KINDS
        or (var.storage_class == ci.StorageClass.STATIC)
    )


def _returned_string(c: ci.Cursor) -> str | None:
    """The string literal a return statement returns, through casts and the implicit
    construction of a std::string; None for anything else."""
    for _ in range(10):
        kids = [ch for ch in c.get_children() if _kind(ch) not in _NOT_VALUE]
        ctor = _kind(c) == K.CALL_EXPR  # std::string("x", allocator): the first argument
        if not kids or (len(kids) != 1 and not ctor):
            return None
        c = kids[0]
        kind = _kind(c)
        if kind == K.STRING_LITERAL:
            return _str(c.spelling)
        if kind not in _THROUGH and kind != K.CALL_EXPR:
            return None
        if kind == K.CALL_EXPR:
            ref = c.referenced
            if ref is None or _kind(ref) != K.CONSTRUCTOR:
                return None
    return None


def _callee_ref(c: ci.Cursor) -> ci.Cursor | None:
    """The reference expression a call is made through, if it names a declaration."""
    for _ in range(4):
        kind = _kind(c)
        if kind in (K.DECL_REF_EXPR, K.MEMBER_REF_EXPR):
            return c
        if kind not in (K.UNEXPOSED_EXPR, K.PAREN_EXPR):
            return None
        children = list(c.get_children())
        if not children:
            return None
        c = children[0]
    return None


def _overridden(c: ci.Cursor) -> list[tuple[str, str]]:
    """(usr, qname) of the methods ``c`` directly overrides, via libclang's
    clang_getOverriddenCursors (not wrapped by the Python bindings)."""
    if not _OVR:
        lib = ci.conf.lib
        get, dispose = lib.clang_getOverriddenCursors, lib.clang_disposeOverriddenCursors
        get.argtypes = [
            ci.Cursor,
            ctypes.POINTER(ctypes.POINTER(ci.Cursor)),
            ctypes.POINTER(ctypes.c_uint),
        ]
        get.restype = None
        dispose.argtypes = [ctypes.POINTER(ci.Cursor)]
        dispose.restype = None
        _OVR["get"], _OVR["dispose"] = get, dispose
    arr, n = ctypes.POINTER(ci.Cursor)(), ctypes.c_uint(0)
    _OVR["get"](c, ctypes.byref(arr), ctypes.byref(n))
    out = []
    try:
        for i in range(n.value):
            o = arr[i]
            o._tu = c._tu  # the bindings need it for follow-up calls (semantic_parent)
            usr = o.get_usr()
            if usr:
                out.append((usr, _qname(o)))
    finally:
        if n.value:
            _OVR["dispose"](arr)
    return out


class TuExtractor:
    def __init__(
        self,
        tc: Toolchain,
        index: ci.Index,
        base_args: list[str],
        flow_paths: tuple[str, ...] = (),
    ) -> None:
        self.tc = tc
        self.flow_paths = tuple(flow_paths)  # C++ control flow for these paths (schema 0.7)
        self.index = index
        self.base_args = base_args
        self._c_args: list[str] | None = None  # C TUs: the compiler's C include list, on first use
        self.done_headers: set[str] = set()  # headers already walked by this process
        self.seen_syms: set[tuple] = set()

    def _base_for(self, main: str) -> list[str]:
        if main.endswith(".c"):
            if self._c_args is None:
                self._c_args = self.tc.base_args("c")
            return self._c_args
        return self.base_args

    def run(self, entry: dict, out_path: Path) -> dict:
        main = entry["file"]
        t0 = time.perf_counter()
        tu = self.index.parse(
            main,
            args=self._base_for(main) + entry["args"],
            options=ci.TranslationUnit.PARSE_DETAILED_PROCESSING_RECORD,
        )
        parse_s = time.perf_counter() - t0
        diags = [d for d in tu.diagnostics if d.severity >= ci.Diagnostic.Error]
        counts: Counter = Counter()
        self.callee_refs: set[int] = set()  # hashes of reference expressions that are callees
        self.write_ops: dict[int, str] = {}  # hashes of reference expressions written -> op
        self.state_cache: dict[int, bool] = {}  # hash of a declaration -> is project state
        self.sources: dict[str, bytes] = {}  # file -> bytes, for _incdec
        walked_headers: set[str] = set()

        with JsonlWriter(out_path) as w:
            self.w, self.counts = w, counts
            for top in tu.cursor.get_children():
                f = top.location.file
                if f is None:
                    continue
                fname = f.name
                if not self.tc.is_project_file(fname):
                    continue
                if _kind(top) == K.INCLUSION_DIRECTIVE:
                    # Every #include line, including ones whose header is already included
                    # (tu.get_includes() lists only headers actually entered: graph gap 3).
                    # Emitted for every TU, not only on a header's first walk.
                    self._include(top, fname)
                    continue
                if fname != main:
                    if fname in self.done_headers:
                        continue
                    walked_headers.add(fname)
                self._walk(top, ctx=None, cls=None)
            walk_s = time.perf_counter() - t0 - parse_s
            w.write(
                {
                    "t": "tu",
                    "file": self.tc.rel(main),
                    "module": self.tc.module_of(self.tc.rel(main)),
                    "parse_s": round(parse_s, 2),
                    "walk_s": round(walk_s, 2),
                    "errors": len(diags),
                    "diag": [
                        f"{self.tc.rel(d.location.file.name) if d.location.file else '?'}:"
                        f"{d.location.line}: {d.spelling}"
                        for d in diags[:20]
                    ],
                    "counts": dict(counts),
                    "headers_walked": len(walked_headers),
                }
            )
        self.done_headers |= walked_headers
        return {
            "file": self.tc.rel(main),
            "parse_s": round(parse_s, 2),
            "walk_s": round(walk_s, 2),
            "errors": len(diags),
            "records": w.count,
        }

    def _include(self, c: ci.Cursor, src: str) -> None:
        inc = c.get_included_file()
        if inc is None:  # header not found; the parse diagnostics report it
            return
        dst = inc.name
        self.w.write(
            {
                "t": "edge",
                "k": "includes",
                "src": self.tc.rel(src),
                "dst": self.tc.rel(dst),
                "line": c.location.line,
                "project": self.tc.is_project_file(dst),
            }
        )
        self.counts["includes"] += 1

    # -- walking ---------------------------------------------------------------------------

    def _walk(self, root: ci.Cursor, ctx, cls) -> None:
        """Iterative pre-order walk. ctx = enclosing function state, cls = enclosing class USR."""
        stack = [(root, ctx, cls)]
        while stack:
            c, ctx, cls = stack.pop()
            kind = _kind(c)
            if kind is None:
                continue
            if kind in SYMBOL_KINDS and not (kind == K.VAR_DECL and ctx is not None):
                usr = self._symbol(c, kind, cls)
                if kind == K.VAR_DECL and usr:
                    self._initialiser(c, usr, usr)
                if kind in FUNCTION_KINDS and c.is_definition():
                    fctx = {
                        "usr": usr,
                        "calls": defaultdict(list),  # (dst usr, dst qname) -> call sites
                        "refs": defaultdict(list),  # functions referred to without a call
                        "types": set(),
                        "writes": defaultdict(list),  # (field usr, qname) -> (site, op)
                        "reads": defaultdict(list),  # (field usr, qname) -> sites
                        "cc": 1,
                    }
                    if self.flow_paths and usr:
                        self._flow(c, usr)
                    # LIFO: the marker goes first so it pops after the whole body.
                    stack.append((_FinishFunction(fctx, c), None, None))
                    self._push_children(stack, c, fctx, cls)
                    continue
                if kind in CLASS_KINDS:
                    self._push_children(stack, c, ctx, usr)
                    continue
            elif isinstance(c, _FinishFunction):
                self._finish_function(c)
                continue
            elif kind == K.CXX_BASE_SPECIFIER and cls:
                ref = c.referenced or c.type.get_declaration()
                busr = ref.get_usr() if ref is not None else ""
                if busr:
                    self.w.write(
                        {
                            "t": "edge",
                            "k": "inherits",
                            "src": cls,
                            "dst": busr,
                            "dst_name": _qname(ref),
                            "access": ACCESS.get(c.access_specifier, ""),
                        }
                    )
                    self.counts["inherits"] += 1
            elif ctx is not None:
                if kind == K.VAR_DECL and c.storage_class == ci.StorageClass.STATIC:
                    # static PyModuleDef def = {...} inside a function; refs belong to it
                    if c.get_usr():
                        self._initialiser(c, c.get_usr(), ctx["usr"])
                if kind == K.CALL_EXPR:
                    ref = c.referenced
                    first = next(iter(c.get_children()), None)
                    if ref is not None and first is not None and _kind(ref) == K.CXX_METHOD:
                        self._mark_method_call(ref, first)
                    cr = _callee_ref(first) if first is not None else None
                    if cr is not None:  # also when unresolved (a call in a template)
                        self.callee_refs.add(cr.hash)
                    if ref is not None:
                        rusr = ref.get_usr()
                        if rusr:
                            site = self._site(c)
                            ctx["calls"][(rusr, _qname(ref))].append(site)
                            for ch in c.get_children():  # the callee expression is not a ref
                                cr = _callee_ref(ch)
                                if cr is not None and cr.referenced is not None:
                                    if cr.referenced.get_usr() == rusr:
                                        self.callee_refs.add(cr.hash)
                            self._callarg(c, ctx["usr"], rusr, site)
                elif kind == K.RETURN_STMT:
                    text = _returned_string(c)
                    if text is not None:  # std::string name() const { return "cylinder"; }
                        rec = {"t": "ret", "src": ctx["usr"], "site": self._site(c), "s": text}
                        self.w.write(rec)
                        self.counts["ret"] += 1
                elif kind in (K.DECL_REF_EXPR, K.MEMBER_REF_EXPR, K.MEMBER_REF):
                    ref = c.referenced
                    if ref is not None and self._is_state(ref):
                        key = (ref.get_usr(), _qname(ref))
                        op = self.write_ops.pop(c.hash, "init" if kind == K.MEMBER_REF else None)
                        if op:
                            ctx["writes"][key].append((self._site(c), op))
                        else:
                            ctx["reads"][key].append(self._site(c))
                    elif kind != K.MEMBER_REF and c.hash not in self.callee_refs:
                        if ref is not None and _kind(ref) in FUNCTION_KINDS and ref.get_usr():
                            ctx["refs"][(ref.get_usr(), _qname(ref))].append(self._site(c))
                elif kind == K.TYPE_REF:
                    ref = c.referenced
                    if ref is not None and ref.get_usr():
                        ctx["types"].add(ref.get_usr())
                elif kind in BRANCH_KINDS:
                    ctx["cc"] += 1
                elif kind == K.BINARY_OPERATOR:
                    op = getattr(c, "binary_operator", None)
                    name = getattr(op, "name", "")
                    if name in ("LAnd", "LOr"):
                        ctx["cc"] += 1
                    elif name == "Assign":
                        self._mark_write(next(iter(c.get_children()), None), "assign")
                elif kind == K.COMPOUND_ASSIGNMENT_OPERATOR:
                    self._mark_write(next(iter(c.get_children()), None), "compound")
                elif kind == K.UNARY_OPERATOR and self._incdec(c):
                    self._mark_write(next(iter(c.get_children()), None), "incdec")
            self._push_children(stack, c, ctx, cls)

    def _flow(self, c: ci.Cursor, usr: str) -> None:
        f = c.location.file
        rel = self.tc.rel(f.name) if f else ""
        if not any(
            fnmatch(rel, f"{x}*") if "*" in x else rel.startswith(x) for x in self.flow_paths
        ):
            return  # a path, or a pattern such as src/Mod/*/App/
        try:
            recs = flow.records(usr, c)
        except Exception:  # a statement shape the builder does not know: no flow, not no TU
            self.counts["flow_failed"] += 1
            return
        for r in recs:
            self.w.write(r)
        self.counts["flow_functions"] += 1

    # -- state access (schema 0.7) ---------------------------------------------------------

    def _is_state(self, ref: ci.Cursor) -> bool:
        """A field, or a namespace- or class-scope variable, declared in the project."""
        h = ref.hash
        hit = self.state_cache.get(h)
        if hit is None:
            k = _kind(ref)
            hit = False
            if k == K.FIELD_DECL or k == K.VAR_DECL:
                parent = ref.semantic_parent
                f = ref.location.file
                hit = (
                    bool(ref.get_usr())
                    and f is not None
                    and self.tc.is_project_file(f.name)
                    and (k == K.FIELD_DECL or (parent is not None and _kind(parent) in SCOPE_KINDS))
                )
            self.state_cache[h] = hit
        return hit

    def _incdec(self, c: ci.Cursor) -> bool:
        """``++x``, ``x--``: read from the source bytes (tokenising every unary operator is
        slow; this binding has no operator kind for unary operators)."""
        ext = c.extent
        f = ext.start.file
        if f is None:
            return False
        src = self.sources.get(f.name)
        if src is None:
            try:
                src = self.sources[f.name] = Path(f.name).read_bytes()
            except OSError:
                src = self.sources[f.name] = b""
        a, b = ext.start.offset, ext.end.offset
        return src[a : a + 2] in (b"++", b"--") or src[b - 2 : b] in (b"++", b"--")

    def _mark_write(self, c: ci.Cursor | None, op: str) -> None:
        """Mark the field or variable expression ``c`` (wrappers stripped) as written, and the
        by-value fields it is a member of as ``part`` writes."""
        while c is not None and _kind(c) in _WRAPPERS:
            c = next(iter(c.get_children()), None)
        if c is not None and op != "call" and _subscript(c):
            c, op = _strip(next(iter(c.get_children()), None)), "item"  # v[i] = x
        while c is not None and _kind(c) in (K.MEMBER_REF_EXPR, K.DECL_REF_EXPR):
            ref = c.referenced
            if ref is None or not self._is_state(ref):
                return
            if op == "call" and ref.type.kind == ci.TypeKind.POINTER:
                return  # a call through a pointer field changes the pointee
            self.write_ops[c.hash] = op
            if _kind(c) != K.MEMBER_REF_EXPR or ref.type.kind == ci.TypeKind.POINTER:
                return
            base = next(iter(c.get_children()), None)
            while base is not None and _kind(base) in _WRAPPERS:
                base = next(iter(base.get_children()), None)
            if base is None or base.referenced is None:
                return
            if base.referenced.type.kind == ci.TypeKind.POINTER:
                return  # p->x = 1: the pointee's x, not a part of p
            c, op = base, "part"

    def _mark_method_call(self, method: ci.Cursor, first: ci.Cursor) -> None:
        """``v = w`` through a class's ``operator=``, or a non-const method called on a field."""
        name = method.spelling
        if name in ASSIGN_OPERATORS:
            self._mark_write(first, "assign")
            return
        if method.is_const_method() or method.is_static_method():
            return
        if name.startswith("operator"):  # an operator call: the first child is the object
            if name not in ACCESS_OPERATORS:  # v[i], *it, it->: written only if assigned to
                self._mark_write(first, "call")
            return
        callee = first
        while callee is not None and _kind(callee) in _WRAPPERS:
            callee = next(iter(callee.get_children()), None)
        if callee is not None and _kind(callee) == K.MEMBER_REF_EXPR:
            self._mark_write(next(iter(callee.get_children()), None), "call")

    def _site(self, c: ci.Cursor) -> str:
        loc = c.location
        f = loc.file
        return f"{self.tc.rel(f.name) if f else '?'}:{loc.line}:{loc.column}"

    def _callarg(self, c: ci.Cursor, src: str, callee: str, site: str) -> None:
        try:
            raw = [a for a in c.get_arguments() if a is not None]
        except Exception:  # some call kinds expose no argument list
            return
        if _implicit_conversion(c) is not None:  # "text" -> std::string: the caller's argument
            return
        args = [_value(a) for a in raw]
        if any(args):
            self.w.write({"t": "callarg", "src": src, "callee": callee, "site": site, "args": args})
            self.counts["callarg"] += 1

    def _initialiser(self, c: ci.Cursor, usr: str, ref_src: str) -> None:
        """A variable initialised with a brace list (namespace or class scope, or a static
        local): its rows (one row for a single struct, one per element for an array of
        structs), and its function refs, written from ``ref_src``."""
        init = next((ch for ch in c.get_children() if _kind(ch) == K.INIT_LIST_EXPR), None)
        if init is None:
            return
        elems = list(init.get_children())
        nested = elems and all(_kind(e) == K.INIT_LIST_EXPR for e in elems)
        rows = [list(e.get_children()) for e in elems] if nested else [elems]
        out, refs = [], defaultdict(list)
        for row in rows[:MAX_ROWS]:
            vals = [_value(e) for e in row]
            out.append(vals)
            for e, v in zip(row, vals, strict=True):
                if v and "fn" in v:
                    refs[(v["fn"], v["name"])].append(self._site(e))
        if not any(v and ("s" in v or "fn" in v or "var" in v) for r in out for v in r):
            return
        f = c.location.file
        self.w.write(
            {
                "t": "init",
                "var": usr,
                "type": c.type.spelling,
                "file": self.tc.rel(f.name) if f else "",
                "line": c.location.line,
                "rows": out,
            }
        )
        self.counts["init"] += 1
        self._write_refs(ref_src, refs)

    def _write_refs(self, src: str, refs: dict) -> None:
        for (dst, dname), sites in refs.items():
            self.w.write(
                {
                    "t": "edge",
                    "k": "refs",
                    "src": src,
                    "dst": dst,
                    "dst_name": dname,
                    "n": len(sites),
                    "sites": list(dict.fromkeys(sites))[:MAX_SITES],
                }
            )
        self.counts["refs"] += len(refs)

    @staticmethod
    def _push_children(stack, c, ctx, cls) -> None:
        children = list(c.get_children())
        for ch in reversed(children):
            stack.append((ch, ctx, cls))

    def _symbol(self, c: ci.Cursor, kind, cls) -> str:
        usr = c.get_usr()
        f = c.location.file
        fname = self.tc.rel(f.name) if f else ""
        key = (usr, fname, c.location.line, c.is_definition())
        if not usr or key in self.seen_syms:
            return usr
        self.seen_syms.add(key)
        rec = {
            "t": "sym",
            "usr": usr,
            "kind": kind.name,
            "name": c.spelling,
            "qname": _qname(c),
            "file": fname,
            "line": c.extent.start.line,
            "end": c.extent.end.line,
            "def": c.is_definition(),
        }
        parent = c.semantic_parent
        if parent is not None and _kind(parent) not in (None, K.TRANSLATION_UNIT):
            pusr = parent.get_usr()
            if pusr:
                rec["parent"] = pusr
        acc = ACCESS.get(c.access_specifier)
        if acc:
            rec["access"] = acc
        if kind in FUNCTION_KINDS:
            rec["sig"] = c.type.spelling
            if kind in (K.CXX_METHOD, K.DESTRUCTOR, K.CONVERSION_FUNCTION):
                flags = []
                if c.is_virtual_method():
                    flags.append("virtual")
                if c.is_pure_virtual_method():
                    flags.append("pure")
                if c.is_static_method():
                    flags.append("static")
                if c.is_const_method():
                    flags.append("const")
                if flags:
                    rec["flags"] = flags
                if c.is_virtual_method():
                    for dst, dname in _overridden(c):
                        rec_o = {"t": "edge", "k": "overrides", "src": usr, "dst": dst}
                        self.w.write(rec_o | {"dst_name": dname})
                        self.counts["overrides"] += 1
        elif kind in (K.FIELD_DECL, K.VAR_DECL, K.TYPEDEF_DECL, K.TYPE_ALIAS_DECL):
            rec["type"] = c.type.spelling
        self.w.write(rec)
        self.counts[kind.name] += 1
        return usr

    def _finish_function(self, fin: _FinishFunction) -> None:
        ctx, c = fin.ctx, fin.cursor
        self.w.write(
            {
                "t": "metric",
                "usr": ctx["usr"],
                "lines": c.extent.end.line - c.extent.start.line + 1,
                "cc": ctx["cc"],
            }
        )
        for (dst, dname), sites in ctx["calls"].items():
            self.w.write(
                {
                    "t": "edge",
                    "k": "calls",
                    "src": ctx["usr"],
                    "dst": dst,
                    "dst_name": dname,
                    "n": len(sites),
                    "sites": list(dict.fromkeys(sites))[:MAX_SITES],  # file:line:col, unique
                }
            )
        self.counts["calls"] += len(ctx["calls"])
        self._write_refs(ctx["usr"], ctx["refs"])
        for dst in ctx["types"]:
            self.w.write({"t": "edge", "k": "uses_type", "src": ctx["usr"], "dst": dst})
        self.counts["uses_type"] += len(ctx["types"])
        for (dst, dname), hits in ctx["writes"].items():
            sites = [site for site, _ in hits]
            self.w.write(
                {
                    "t": "edge",
                    "k": "writes",
                    "src": ctx["usr"],
                    "dst": dst,
                    "dst_name": dname,
                    "n": len(hits),
                    "ops": sorted({op for _, op in hits}),
                    "sites": list(dict.fromkeys(sites))[:MAX_SITES],
                }
            )
        self.counts["writes"] += len(ctx["writes"])
        for (dst, dname), sites in ctx["reads"].items():
            self.w.write(
                {
                    "t": "edge",
                    "k": "reads",
                    "src": ctx["usr"],
                    "dst": dst,
                    "dst_name": dname,
                    "n": len(sites),
                    "sites": list(dict.fromkeys(sites))[:MAX_SITES],
                }
            )
        self.counts["reads"] += len(ctx["reads"])


class _FinishFunction:
    """Stack marker: emit a function's metrics and edges after its body is walked."""

    __slots__ = ("ctx", "cursor")

    def __init__(self, ctx, cursor) -> None:
        self.ctx, self.cursor = ctx, cursor

    # Looks enough like a cursor for the walk loop's kind lookup.
    @property
    def kind(self):
        return K.UNEXPOSED_DECL
