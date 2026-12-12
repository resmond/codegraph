"""Where a receiver comes from: ``doc`` in ``doc.recompute()`` -> ``FreeCAD.newDocument()``.

Syntax only. A local name, or a ``self`` attribute assigned in its class, is replaced by what is
assigned to it, until the chain starts at an import, a parameter or a definition of the module.
Knowing what ``FreeCAD.newDocument`` returns is the boundary lift's job. An origin is Python
text, normalised so that the lift can parse it again:

- ``FreeCAD.newDocument().addObject('Part::Box')``: calls keep only a string literal given first;
- ``x[0]``: an element of ``x`` (a subscript, or the variable of a loop over ``x``);
- ``_param_('<function id>', 'obj', 1)``: the parameter at that position (``self`` is 0;
  -1 for one that can only be given by name);
- ``_self_('<class id>')``: an object of the class (or of one derived from it), ``_class_('<class
  id>')`` the class itself, ``_super_('<class id>')`` the object seen as its base classes;
- ``_value_``: a literal, a comparison, an f-string: never an object of another language;
- ``_items_``: a list, tuple, set, dict or comprehension; its elements are not followed.

A name with several assignments has several origins (``None`` is ignored). If one of them cannot
be followed (tuple unpacking, a ``with`` target), or there are more than MAX_ORIGINS, the
receiver is unknown and nothing is written. ``s = Part.read(f); s = s.fuse(t)`` is followed round
once: ``Part.read()`` and ``Part.read().fuse()``.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field

MAX_ORIGINS = 4
MAX_TEXT = 240
MAX_DEPTH = 12
MAX_STEPS = 2000  # expressions looked at for one receiver
VALUE = "_value_"
ITEMS = "_items_"
_UNKNOWN = object()
_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
_ITEMS = (
    ast.List,
    ast.Dict,
    ast.Set,
    ast.Tuple,
    ast.ListComp,
    ast.SetComp,
    ast.DictComp,
    ast.GeneratorExp,
)


@dataclass
class _Element:
    """One element of an iterable (a loop variable)."""

    of: ast.expr


@dataclass
class _Param:
    text: str


@dataclass(eq=False)  # hashed by identity: scopes are keys of Origins._memo
class Scope:
    """The names one function (or the module) binds, and where to look next."""

    names: dict[str, list] = field(default_factory=dict)
    parent: Scope | None = None  # the enclosing function or module, never a class
    attrs: SelfAttrs | None = None  # of the class whose method this is
    self_name: str | None = None


@dataclass(eq=False)
class SelfAttrs:
    """``self.x = value`` in all methods of one class, and ``x = value`` in its body:
    name -> [(value, the scope it is written in)]."""

    cls: str = ""  # the class's id
    names: dict[str, list[tuple[object, Scope]]] = field(default_factory=dict)


def class_attrs(cls: str, body, scope: Scope) -> SelfAttrs:
    """A class's attributes, so far those its body assigns."""
    out = SelfAttrs(cls)
    for n in body:
        targets = n.targets if isinstance(n, ast.Assign) else []
        if isinstance(n, ast.AnnAssign) and n.value is not None:
            targets = [n.target]
        for t in targets:
            names: dict[str, list] = {}
            _bind(t, n.value, names, [], None)
            for name, values in names.items():
                out.names.setdefault(name, []).extend((v, scope) for v in values)
    return out


def _in_scope(body):
    stack = list(body)
    while stack:
        n = stack.pop()
        yield n
        if not isinstance(n, _SCOPES):
            stack.extend(ast.iter_child_nodes(n))


def _bind(target, value, names: dict, attrs: list, self_name: str | None) -> None:
    if isinstance(target, ast.Name):
        names.setdefault(target.id, []).append(value)
    elif isinstance(target, (ast.Tuple, ast.List)):
        for t in target.elts:
            _bind(t, _UNKNOWN, names, attrs, self_name)
    elif isinstance(target, ast.Starred):
        _bind(target.value, _UNKNOWN, names, attrs, self_name)
    elif (
        isinstance(target, ast.Attribute)
        and isinstance(target.value, ast.Name)
        and target.value.id == self_name
    ):
        attrs.append((target.attr, value))


def scope_of(
    body,
    parent: Scope | None = None,
    fn=None,
    fid: str = "",
    cls: SelfAttrs | None = None,
) -> Scope:
    """The bindings of one function or module body; with ``cls`` also adds its ``self.x``."""
    s = Scope(parent=parent, attrs=cls)
    if fn is not None:
        a = fn.args
        params = [*a.posonlyargs, *a.args]
        decorators = {d.id for d in fn.decorator_list if isinstance(d, ast.Name)}
        if cls is not None and params and "staticmethod" not in decorators:
            s.self_name = params[0].arg
        for i, p in enumerate(params):
            s.names[p.arg] = [_Param(f"_param_({fid!r}, {p.arg!r}, {i})")]
        if s.self_name and cls.cls:
            of_class = "classmethod" in decorators or fn.name in ("__new__", "__init_subclass__")
            s.names[s.self_name] = [
                _Param(f"{'_class_' if of_class else '_self_'}({cls.cls!r})"),
            ]
        for p in a.kwonlyargs:
            s.names[p.arg] = [_Param(f"_param_({fid!r}, {p.arg!r}, -1)")]
        for p in (a.vararg, a.kwarg):
            if p is not None:
                s.names[p.arg] = [_UNKNOWN]
    attrs: list = []
    for n in _in_scope(body):
        if isinstance(n, ast.Assign):
            for t in n.targets:
                _bind(t, n.value, s.names, attrs, s.self_name)
        elif isinstance(n, ast.AnnAssign) and n.value is not None:
            _bind(n.target, n.value, s.names, attrs, s.self_name)
        elif isinstance(n, ast.AugAssign):
            _bind(n.target, _UNKNOWN, s.names, attrs, s.self_name)
        elif isinstance(n, ast.NamedExpr):
            _bind(n.target, n.value, s.names, attrs, s.self_name)
        elif isinstance(n, (ast.For, ast.AsyncFor, ast.comprehension)):
            _bind(n.target, _Element(n.iter), s.names, attrs, s.self_name)
        elif isinstance(n, (ast.With, ast.AsyncWith)):
            for item in n.items:
                if item.optional_vars is not None:
                    _bind(item.optional_vars, _UNKNOWN, s.names, attrs, s.self_name)
        elif isinstance(n, ast.ExceptHandler) and n.name:
            s.names.setdefault(n.name, []).append(_UNKNOWN)
        elif isinstance(n, (ast.Global, ast.Nonlocal)):
            for name in n.names:
                s.names.setdefault(name, []).append(_UNKNOWN)
        elif isinstance(n, ast.Lambda):
            for p in (*n.args.posonlyargs, *n.args.args, *n.args.kwonlyargs):
                s.names.setdefault(p.arg, []).append(_UNKNOWN)
    if cls is not None:
        for name, value in attrs:
            cls.names.setdefault(name, []).append((value, s))
    return s


class Origins:
    """Follows receivers in one module. ``resolve`` is the extractor's import / local lookup."""

    def __init__(self, resolve) -> None:
        self.resolve = resolve
        self._memo: dict[tuple, frozenset[str] | None] = {}

    def of(self, node: ast.expr, scope: Scope) -> list[str] | None:
        self._steps = 0
        got = self._expr(node, scope, (), 0)
        return sorted(got) if got else None

    def arguments(self, call: ast.Call, scope: Scope) -> dict:
        """What a call passes: ``args`` by position and ``kw`` by name, each a list of origins
        ([] for ``None``) or null when unknown. ``star``: more may come from ``*a`` or ``**k``."""

        def one(node):
            self._steps = 0
            got = self._expr(node, scope, (), 0)
            return None if got is None else sorted(got)

        out: dict = {}
        args = []
        for a in call.args:
            if isinstance(a, ast.Starred):
                out["star"] = True
                break
            args.append(one(a))
        kw = {k.arg: one(k.value) for k in call.keywords if k.arg}
        if any(k.arg is None for k in call.keywords):
            out["star"] = True
        if args:
            out["args"] = args
        if kw:
            out["kw"] = kw
        return out

    def _union(self, parts) -> frozenset[str] | None:
        out: set[str] = set()
        for p in parts:
            if p is None:
                return None
            out |= p
        return frozenset(out) if len(out) <= MAX_ORIGINS else None

    def _binding(self, key, values, seen, depth) -> frozenset[str] | None:
        """``values``: (value, scope) pairs assigned to one name."""
        if seen.count(key) == 2:
            return frozenset()  # s = s.fuse(t), already once round: adds nothing new
        if key in self._memo:
            return self._memo[key]
        got = self._union(self._value(v, s, (*seen, key), depth + 1) for v, s in values)
        if not seen:  # inside a cycle the answer depends on where it was entered
            self._memo[key] = got
        return got

    def _value(self, v, scope, seen, depth) -> frozenset[str] | None:
        if v is _UNKNOWN:
            return None
        if isinstance(v, _Param):
            return frozenset([v.text])
        if isinstance(v, _Element):
            return self._suffix(self._expr(v.of, scope, seen, depth), "[0]")
        return self._expr(v, scope, seen, depth)

    @staticmethod
    def _suffix(base: frozenset[str] | None, suffix: str) -> frozenset[str] | None:
        if base is None:
            return None
        out = frozenset(b + suffix for b in base)
        return None if any(len(x) > MAX_TEXT for x in out) else out

    def _expr(self, n, scope: Scope, seen: tuple, depth: int) -> frozenset[str] | None:
        self._steps += 1
        if depth > MAX_DEPTH or self._steps > MAX_STEPS:
            return None
        if isinstance(n, ast.Constant):
            return frozenset() if n.value is None else frozenset([VALUE])
        if isinstance(n, (ast.JoinedStr, ast.Compare)):
            return frozenset([VALUE])
        if isinstance(n, _ITEMS):
            return frozenset([ITEMS])
        if isinstance(n, ast.IfExp):
            return self._union(self._expr(x, scope, seen, depth + 1) for x in (n.body, n.orelse))
        if isinstance(n, ast.BoolOp):
            return self._union(self._expr(x, scope, seen, depth + 1) for x in n.values)
        if isinstance(n, ast.NamedExpr):
            return self._expr(n.value, scope, seen, depth + 1)
        if isinstance(n, ast.Name):
            return self._name(n.id, scope, seen, depth)
        if isinstance(n, ast.Attribute):
            if (
                isinstance(n.value, ast.Name)
                and n.value.id == scope.self_name
                and scope.attrs is not None
            ):
                values = scope.attrs.names.get(n.attr)
                if values:
                    return self._binding((scope.attrs, n.attr), values, seen, depth)
                # a method, or a base class's attribute: what the class is, is known
            return self._suffix(self._expr(n.value, scope, seen, depth + 1), f".{n.attr}")
        if isinstance(n, ast.Subscript):
            if isinstance(n.slice, ast.Slice):
                return self._expr(n.value, scope, seen, depth + 1)
            return self._suffix(self._expr(n.value, scope, seen, depth + 1), "[0]")
        if isinstance(n, ast.Call):
            if isinstance(n.func, ast.Name) and n.func.id == "super" and not n.args:
                s = scope
                while s is not None and s.attrs is None:
                    s = s.parent
                return frozenset([f"_super_({s.attrs.cls!r})"]) if s and s.attrs.cls else None
            first = n.args[0] if n.args else None
            for k in n.keywords:
                if first is None and k.arg == "type":
                    first = k.value
            literal = isinstance(first, ast.Constant) and isinstance(first.value, str)
            arg = repr(first.value) if literal and len(first.value) <= 60 else ""
            return self._suffix(self._expr(n.func, scope, seen, depth + 1), f"({arg})")
        return None

    def _name(self, name: str, scope: Scope, seen, depth) -> frozenset[str] | None:
        s = scope
        while s is not None:
            if name in s.names:
                return self._binding((s, name), [(v, s) for v in s.names[name]], seen, depth)
            s = s.parent
        res = self.resolve([name])
        return frozenset([res[1]]) if res else None

    def returned(self, body, scope: Scope) -> list[str] | None:
        """The origins of what a function returns (``return`` without a value is ignored)."""
        self._steps = 0
        values = [n.value for n in _in_scope(body) if isinstance(n, ast.Return) and n.value]
        if any(isinstance(n, (ast.Yield, ast.YieldFrom)) for n in _in_scope(body)):
            return None
        got = self._union(self._expr(v, scope, (), 0) for v in values)
        return sorted(got) if got else None

    def fields(self, attrs: SelfAttrs) -> dict[str, list[str] | None]:
        """What each attribute of a class is given; ``None`` when one value is unknown. Left out
        when only ``None`` is."""
        out = {}
        for name, values in sorted(attrs.names.items()):
            self._steps = 0
            got = self._binding((attrs, name), values, (), 0)
            if got != frozenset():
                out[name] = None if got is None else sorted(got)
        return out
