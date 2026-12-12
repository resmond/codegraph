"""What a Python expression is, from its origin (``pycall.recv``, ``pyret``, arguments).

The part that holds for any Python project: classes of the project, what their methods return
and their fields hold. ``op = Pocket(obj); op.run()`` is ``Pocket.run``. The FreeCAD boundary
lift (``codegraph_boundaries.types``) adds the types behind its C++ API on top.

A type is ``None`` (unknown), ``VALUE`` (a number, string, ...), or one of the classes below. A
name with several origins has all of them answer; one unknown makes the whole unknown, so a
link is only made when every assignment seen is understood. Not seen: assignments from outside
the class or module, ``setattr``, and what a caller outside the project passes."""

from __future__ import annotations

import ast
from dataclasses import dataclass

from .pynames import Passed, PyNames

VALUE = "value"


@dataclass(frozen=True)
class Many:
    """A list or tuple (or the values of a dict) of one type."""

    of: object


@dataclass(frozen=True)
class Func:
    """Something that can be called, and what that gives (``None``: unknown)."""

    returns: object


@dataclass(frozen=True)
class Module:
    name: str


@dataclass(frozen=True)
class PyInst:
    """An object of a project class (or of a class derived from it)."""

    cls: str
    above: bool = False  # ``super()``: only what its bases define


@dataclass(frozen=True)
class PyClassRef:
    """The class itself: calling it makes an object."""

    cls: str


def property_ids(funcs: dict[str, dict]) -> set[str]:
    """The ids of the methods read without a call, by their decorators."""
    return {
        i
        for i, f in funcs.items()
        if any(
            d.rsplit(".", 1)[-1] in ("property", "cached_property") for d in f.get("decorators", ())
        )
    }


class PyModel:
    def __init__(
        self,
        names: PyNames,
        bases: dict[str, list[str]] | None = None,
        returns: dict[str, list[str]] | None = None,
        passed: dict[str, list[Passed]] | None = None,
        fields: dict[tuple[str, str], list[str] | None] | None = None,
        properties: set[str] | None = None,
    ) -> None:
        """``bases``: class id -> its bases as written; ``returns``: function id -> origins of
        what it returns; ``passed``: function id -> what each call passes (only functions whose
        callers are all seen); ``fields``: (class id, name) -> origins of what ``self.name`` is
        given in the class, ``None`` when one is unknown; ``properties``: ids of methods read
        without a call."""
        self.names, self.bases = names, bases or {}
        self.returns, self.passed = returns or {}, passed or {}
        self.fields, self.properties = fields or {}, properties or set()
        self._mro: dict[str, tuple[list[str], bool]] = {}
        self._memo: dict[str, object] = {}

    # ---- classes ----

    def mro(self, cls: str) -> list[str]:
        """The class, then its project bases, breadth first."""
        return self._line(cls)[0]

    def closed(self, cls: str) -> bool:
        """Are all its bases project classes (or ``object``)?"""
        return self._line(cls)[1]

    def _line(self, cls: str) -> tuple[list[str], bool]:
        if cls not in self._mro:
            out, queue, closed = [], [cls], True
            while queue:
                c = queue.pop(0)
                if c in out:
                    continue
                out.append(c)
                for b in self.bases.get(c, []):
                    hit = self.names.find(b)
                    if hit and self.names.labels[hit] == "PyClass":
                        queue.append(hit)
                    elif b != "object":
                        closed = False
            self._mro[cls] = out, closed
        return self._mro[cls]

    def method(self, cls: str, name: str, above: bool = False) -> str | None:
        """The function ``name`` of the class: its own, or the nearest base's."""
        line = self.mro(cls)[1 if above else 0 :]
        return next((f"{c}.{name}" for c in line if self._is(f"{c}.{name}", "PyFunc")), None)

    def _is(self, i: str, label: str) -> bool:
        return self.names.labels.get(i) == label

    # ---- evaluation ----

    def type_of(self, origin: str) -> object:
        if origin not in self._memo:
            self._memo[origin] = None  # a function that returns its own call
            try:
                node = ast.parse(origin, mode="eval").body
            except SyntaxError:
                node = None
            self._memo[origin] = self._eval(node) if node is not None else None
        return self._memo[origin]

    def _eval(self, n: ast.expr) -> object:
        if isinstance(n, ast.Name):
            return {"_value_": VALUE, "_items_": Many(None)}.get(n.id) or Module(n.id)
        if isinstance(n, ast.Attribute):
            return self._attribute(self._eval(n.value), n.attr)
        if isinstance(n, ast.Subscript):
            base = self._eval(n.value)
            return base.of if isinstance(base, Many) else VALUE if base == VALUE else None
        if isinstance(n, ast.Call):
            if isinstance(n.func, ast.Name) and n.func.id == "_param_":
                fid, name = n.args[0].value, n.args[1].value
                return self._parameter(fid, name, ast.literal_eval(n.args[2]))
            if isinstance(n.func, ast.Name) and n.func.id in ("_self_", "_super_", "_class_"):
                cls = n.args[0].value
                return (
                    PyClassRef(cls)
                    if n.func.id == "_class_"
                    else PyInst(cls, n.func.id == "_super_")
                )
            return self._called(n)
        return None

    def _called(self, n: ast.Call) -> object:
        f = self._eval(n.func)
        if isinstance(f, PyClassRef):
            return PyInst(f.cls)
        return f.returns if isinstance(f, Func) else VALUE if f == VALUE else None

    def _all(self, origins: list[str] | None) -> object:
        """What several origins have in common; unknown when one of them is."""
        got: object = None
        for o in origins or ():
            t = self.type_of(o)
            if t is None:
                return None
            got = t if got is None else self._common(got, t)
            if got is None:
                return None
        return got

    def _parameter(self, fid: str, name: str, pos: int) -> object:
        """What every seen caller passes: one type, or the nearest base of several. A caller that
        passes something unknown makes the parameter unknown; None and an argument left out
        say nothing."""
        me = f"_param_({fid!r}, {name!r}, {pos})"
        got: object = None
        for call in self.passed.get(fid, ()):
            origins = call.argument(name, pos)
            if origins is None:
                return None
            for o in origins:
                if o == me:
                    continue  # a recursive call handing it on
                t = self.type_of(o)
                if t is None or isinstance(t, (Module, Func, PyClassRef)):
                    return None
                got = t if got is None else self._common(got, t)
                if got is None:
                    return None
        return got

    def _common(self, a: object, b: object) -> object:
        if a == b:
            return a
        if isinstance(a, PyInst) and isinstance(b, PyInst):
            line = set(self.mro(b.cls))
            return next((PyInst(c) for c in self.mro(a.cls) if c in line), None)
        return None

    def _attribute(self, base: object, name: str) -> object:
        if base == VALUE:
            return VALUE
        if isinstance(base, Module):
            return self._module_member(base.name, name)
        if isinstance(base, PyClassRef):
            fid = self.method(base.cls, name)
            return Func(self._all(self.returns.get(fid))) if fid else None
        if isinstance(base, PyInst):
            fid = self.method(base.cls, name, base.above)
            if fid:
                got = self._all(self.returns.get(fid))
                return got if fid in self.properties else Func(got)
            for c in self.mro(base.cls):
                if (c, name) in self.fields:
                    return self._all(self.fields[(c, name)])
        return None  # a list's own methods, an unknown

    def _module_member(self, module: str, name: str) -> object:
        key = f"{module}.{name}"
        own = self.names.find(key)
        if own and self._is(own, "PyClass"):
            return PyClassRef(own)
        if own:
            return Func(self._all(self.returns.get(own)))
        return Module(key)

    # ---- questions ----

    def called(self, origins: list[str] | None, name: str) -> list[str] | None:
        """The project functions ``<receiver>.<name>()`` runs, one per origin of the receiver;
        ``[]`` when the receiver is known and has none; ``None`` when it is not known."""
        types = [self.type_of(o) for o in origins or []]
        if not types or not all(isinstance(t, (PyInst, PyClassRef)) for t in types):
            return None
        found = {self.method(t.cls, name, getattr(t, "above", False)) for t in types}
        return sorted(f for f in found if f)
