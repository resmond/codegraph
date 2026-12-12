"""What a Python receiver is, from its origin (``pycall.recv`` / ``pyattr.recv``).

Pure rules over facts both sides already state:
- the binding tables name each Python type and the C++ ``XxxPy`` class behind it, and those
  classes' ``inherits`` edges give the Python types' bases;
- a C++ class's ``getPyObject`` constructs the binding object it is seen as: document objects,
  view providers, and property values (``App::PropertyPlacement`` -> ``Base.Placement``);
- the ``.pyi`` stubs annotate what functions return and what attributes hold;
- ``addObject("Part::Box")`` names the C++ class of the new object.

``TypeModel.member`` answers what ``<receiver>.<name>`` is:
- ``typed``: the type has that member (its own or inherited): one endpoint;
- ``narrowed``: the type does not, but types derived from it do (the object may be one of them);
- ``none``: the type is known and no such member exists: a Python-side property or method;
- ``None``: the receiver is not known; the caller falls back to the name alone.
"""

from __future__ import annotations

import ast
from collections import defaultdict
from dataclasses import dataclass

from .callers import Passed, PyNames
from .rules import Lift

DOCUMENT_OBJECT = "App::DocumentObject"
VIEW_PROVIDER = "Gui::ViewProviderDocumentObject"
EXTENSION = "App::Extension"
# property classes whose getPyObject hands on an object made elsewhere
PROPERTY_VALUES = {"Part::PropertyPartShape": "Part.Shape"}
# modules that also hold the Base and App types
_REEXPORTS = frozenset(["FreeCAD", "App", "FreeCAD.Base", "FreeCAD.Units", "FreeCAD.App"])


@dataclass(frozen=True)
class Inst:
    """An object: its binding class and, for document objects and view providers, its C++ class."""

    py: str | None = None  # usr of the XxxPy class
    cpp: str | None = None  # usr of the C++ class


@dataclass(frozen=True)
class Many:
    """A list or tuple (or the values of a dict) of one type."""

    of: object


@dataclass(frozen=True)
class Func:
    """Something callable, with what calling it gives."""

    returns: object


@dataclass(frozen=True)
class Module:
    name: str


VALUE = "value"  # a number, string, container of those: never one of our types
_VALUES = frozenset("str int float bool bytes complex None NoneType".split())
_MANY = frozenset("list List tuple Tuple Sequence Iterable set Set frozenset Iterator".split())
# stub folders whose classes the other stubs name (any other folder's class of that name is not
# meant: `Edge` in a Part stub is not Mesh.Edge)
_SHARED = frozenset(["src/Base", "src/App", "src/Gui", "src/Gui/Selection", "src/Mod/Part/App"])
_MAKES = frozenset(["addObject", "newObject"])
_WRAPPERS = frozenset("Final Optional ClassVar Annotated".split())


class TypeModel:
    def __init__(
        self,
        lift: Lift,
        stubs: dict[str, str],
        inits: list[dict],
        classes: dict[str, str],
        inherits: dict[str, list[str]],
        py_of: dict[str, str],
        fields: list[dict],
        params: dict[tuple[str, int], str],
        returns: dict[str, list[str]] | None = None,
        passed: dict[str, list[Passed]] | None = None,
        names: PyNames | None = None,
    ) -> None:
        """``classes``: usr -> qname of C++ classes; ``inherits``: usr -> base usrs; ``py_of``:
        C++ class usr -> usr of the binding class its getPyObject constructs; ``params``:
        (Python function id, position) -> C++ class name of the object C++ passes there;
        ``returns``: Python function id -> the origins of what it returns; ``passed``: function
        id -> what each call to it passes (only functions whose callers are all seen)."""
        self.passed = passed or {}
        self.returns = returns or {}
        self.names = names or PyNames(dict.fromkeys(self.returns, "PyFunc"))
        self.lift, self.inherits, self.params = lift, inherits, params
        self.qnames = classes
        self.by_qname = {q: u for u, q in classes.items()}
        self.py_of = py_of
        self.key: dict[str, str] = {}  # binding class usr -> Python type name
        for i in inits:
            if i["type"].endswith("PyTypeObject") and i["var"].endswith("@Type") and i["rows"]:
                name = next((v["s"] for v in i["rows"][0] if v and v.get("at") == "tp_name"), None)
                if name:
                    self.key[i["var"].removesuffix("@Type")] = name
        self.usr_of_key = {k: u for u, k in self.key.items()}
        self._lin: dict[str, list[str]] = {}
        self.cpp_of = {}  # binding class -> the C++ class seen as it (not a property holding one)
        for cpp, py in py_of.items():
            if classes.get(cpp, "").rsplit("::", 1)[-1].startswith("Property"):
                continue
            base = py.removesuffix("Py")
            if py not in self.cpp_of or cpp == base:
                self.cpp_of[py] = cpp
        self.prop: dict[str, dict[str, str]] = defaultdict(dict)  # C++ class -> name -> type
        for f in fields:
            if f"ep:fc-prop:{f['name']}" in lift.endpoints and f.get("parent"):
                self.prop[f["parent"]][f["name"]] = f["type"]
        self.derived: dict[str, set[str]] = defaultdict(set)
        for sub, bases in inherits.items():
            for b in bases:
                self.derived[b].add(sub)
        self.modules = {u for u, e in lift.endpoints.items() if e.kind == "module"}
        self._below: dict[Inst, tuple[set[str], set[str]]] = {}
        self._memo: dict[str, object] = {}
        self._read_stubs(
            stubs, {i["file"]: i["var"] for i in inits if i["type"].endswith("PyTypeObject")}
        )

    # ---- stubs ----

    def _read_stubs(self, stubs: dict[str, str], type_vars: dict[str, str]) -> None:
        self.stem: dict[str, list[tuple[str, str]]] = defaultdict(list)  # class -> (dir, usr)
        trees = {}
        by_src = {}
        for gen, var in type_vars.items():
            if "/src/" in gen and gen.endswith("Py.cpp"):
                by_src["src/" + gen.split("/src/", 1)[1].removesuffix("Py.cpp")] = var
        for path, text in stubs.items():
            try:
                trees[path] = ast.parse(text)
            except SyntaxError:
                continue
            var = by_src.get(path.removesuffix(".pyi"))
            if var:
                folder, name = path.rsplit("/", 1)
                self.stem[name.removesuffix(".pyi")].append((folder, var.removesuffix("@Type")))
        self.ann: dict[str, list[tuple[ast.expr, str]]] = defaultdict(list)  # key -> annotations
        self.callables: set[str] = set()
        for path, tree in trees.items():
            folder, name = path.rsplit("/", 1)
            if name.endswith(".module.pyi"):
                self._annotations(tree.body, name.removesuffix(".module.pyi"), folder)
                continue
            var = by_src.get(path.removesuffix(".pyi"))
            key = self.key.get(var.removesuffix("@Type")) if var else None
            cls = next((n for n in tree.body if isinstance(n, ast.ClassDef)), None)
            if key and cls:
                self._annotations(cls.body, key, folder)

    def _annotations(self, body, owner: str, folder: str) -> None:
        for n in body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.callables.add(f"{owner}.{n.name}")
                if n.returns is not None:
                    self.ann[f"{owner}.{n.name}"].append((n.returns, folder))
            elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
                self.ann[f"{owner}.{n.target.id}"].append((n.annotation, folder))

    def _named(self, name: str, folder: str, module: str) -> object:
        """A class named in an annotation, or None."""
        if name in _VALUES:
            return VALUE
        for m in (module, module.split(".")[0]):  # Part.module.pyi: `Shape` is Part.Shape
            if f"{m}.{name}" in self.usr_of_key:
                return self._inst(self.usr_of_key[f"{m}.{name}"])
        for n in (name, name.lstrip("_")):
            hits = self.stem.get(n, [])
            near = [u for d, u in hits if d == folder] or [u for d, u in hits if d in _SHARED]
            if len(set(near)) == 1:
                return self._inst(near[0])
        usr = self._reexport("FreeCAD", name)
        return self._inst(usr) if usr else None

    def _inst(self, py: str) -> Inst:
        twin = py.removesuffix("Py")
        return Inst(py, self.cpp_of.get(py) or (twin if twin in self.qnames else None))

    def _annotation(self, n: ast.expr, folder: str, module: str) -> object:
        def rec(x):
            return self._annotation(x, folder, module)

        if isinstance(n, ast.Constant):
            if isinstance(n.value, str):
                try:
                    return rec(ast.parse(n.value, mode="eval").body)
                except SyntaxError:
                    return None
            return VALUE  # None
        if isinstance(n, ast.Name):
            return self._named(n.id, folder, module)
        if isinstance(n, ast.Attribute):
            return self._named(n.attr, folder, module)
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.BitOr):
            return self._either([rec(n.left), rec(n.right)])
        if isinstance(n, ast.Subscript):
            head = (
                n.value.attr if isinstance(n.value, ast.Attribute) else getattr(n.value, "id", "")
            )
            args = n.slice.elts if isinstance(n.slice, ast.Tuple) else [n.slice]
            args = [a for a in args if not (isinstance(a, ast.Constant) and a.value is Ellipsis)]
            if head in _WRAPPERS:
                return rec(args[0])
            if head == "Union":
                return self._either([rec(a) for a in args])
            if head in _MANY:
                parts = {rec(a) for a in args}
                return Many(parts.pop()) if len(parts) == 1 else None
            if head in ("dict", "Dict", "Mapping"):
                return Many(rec(args[-1]))
            if head == "Literal":
                return VALUE
        return None

    @staticmethod
    def _either(parts: list) -> object:
        """A union: the one object type among plain values (``Document | None``)."""
        if any(p is None for p in parts):
            return None
        rest = {p for p in parts if p != VALUE}
        return VALUE if not rest else rest.pop() if len(rest) == 1 else None

    def _declared(self, key: str, owner_module: str) -> object:
        anns = self.ann.get(key)
        if not anns:
            return None
        got = {self._annotation(a, folder, owner_module) for a, folder in anns}
        return got.pop() if len(got) == 1 else None  # overloads that disagree: unknown

    # ---- classes ----

    def lineage(self, usr: str) -> list[str]:
        """The class, then its bases, breadth first."""
        if usr not in self._lin:
            out, queue = [], [usr]
            while queue:
                u = queue.pop(0)
                if u not in out:
                    out.append(u)
                    queue += self.inherits.get(u, [])
            self._lin[usr] = out
        return self._lin[usr]

    def descendants(self, usr: str) -> set[str]:
        out, stack = set(), [usr]
        while stack:
            for d in self.derived.get(stack.pop(), ()):
                if d not in out:
                    out.add(d)
                    stack.append(d)
        return out

    def cpp_object(self, type_name: str) -> Inst | None:
        """``Part::Box``, ``Part::FeaturePython`` -> the object's C++ class and binding class."""
        names = [type_name]
        if type_name.endswith("Python"):  # FeaturePythonT<Feature>: an alias, not a class
            names.append(type_name.removesuffix("Python"))
            names.append(DOCUMENT_OBJECT)
        if type_name == "App::GeometryPython":
            names = ["App::GeoFeature"]
        for n in names:
            usr = self.by_qname.get(n)
            if usr:
                return self.instance_of(usr)
        return None

    def instance_of(self, usr: str) -> Inst:
        py = next((self.py_of[c] for c in self.lineage(usr) if c in self.py_of), None)
        return Inst(py, usr)

    def _py_classes(self, t: Inst) -> list[str]:
        out = list(self.lineage(t.py)) if t.py else []
        for c in self.lineage(t.cpp) if t.cpp else []:  # extensions add their methods
            if f"{c}Py" in self.key and f"{c}Py" not in out:
                out.append(f"{c}Py")
        return out

    def _property(self, t: Inst, name: str) -> str | None:
        """The C++ type of the property ``name`` of the object, if it has one."""
        for c in self.lineage(t.cpp) if t.cpp else []:
            if name in self.prop.get(c, {}):
                return self._property_class(self.prop[c][name], c)
        return None

    def _property_class(self, spelled: str, owner: str) -> str:
        spelled = spelled.replace("const ", "").strip(" &*")
        scope = self.qnames.get(owner, "").split("::")[:-1]
        while True:  # PropertyBool inside namespace App
            q = "::".join([*scope, spelled])
            if q in self.by_qname:
                return self.by_qname[q]
            if not scope:
                return ""
            scope.pop()

    def _property_value(self, cls: str) -> object:
        """What reading a property of this class gives in Python."""
        line = [self.qnames.get(c, "") for c in self.lineage(cls)] if cls else []
        if "App::PropertyLink" in line or "App::PropertyXLink" in line:
            return self.cpp_object(DOCUMENT_OBJECT)
        if any(q in ("App::PropertyLinkList", "App::PropertyXLinkList") for q in line):
            return Many(self.cpp_object(DOCUMENT_OBJECT))
        for q in line:
            if PROPERTY_VALUES.get(q) in self.usr_of_key:
                return self._inst(self.usr_of_key[PROPERTY_VALUES[q]])
        for c in self.lineage(cls) if cls else []:
            if c in self.py_of:
                got = self._inst(self.py_of[c])
                return Many(got) if self.qnames.get(cls, "").endswith("List") else got
        return None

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
                pos = ast.literal_eval(n.args[2])
                q = self.params.get((fid, pos))
                return self.cpp_object(q) if q else self._parameter(fid, name, pos)
            if isinstance(n.func, ast.Attribute) and n.func.attr in _MAKES and n.args:
                return self.cpp_object(n.args[0].value)
            if isinstance(n.func, ast.Attribute) and n.func.attr == "LazyLoader" and n.args:
                return Module(n.args[0].value)
            f = self._eval(n.func)
            return f.returns if isinstance(f, Func) else VALUE if f == VALUE else None
        return None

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
                if t is None or isinstance(t, (Module, Func)):
                    return None
                got = t if got is None else self._common(got, t)
                if got is None:
                    return None
        return got

    def _common(self, a: object, b: object) -> object:
        if a == b:
            return a
        if not (isinstance(a, Inst) and isinstance(b, Inst)):
            return None  # a string here, an object there
        if a.cpp and b.cpp:
            line = set(self.lineage(b.cpp))
            for c in self.lineage(a.cpp):
                if c in line and any(
                    self.qnames.get(x) in (DOCUMENT_OBJECT, VIEW_PROVIDER) for x in self.lineage(c)
                ):
                    return self.instance_of(c)
        line = set(self.lineage(b.py)) if b.py else set()
        base = next((c for c in (self.lineage(a.py) if a.py else []) if c in line), None)
        # the roots every binding type shares say nothing about the object
        if base is None or self.key.get(base, "").startswith(("Base.Persistence", "Base.Base")):
            return None
        return self._inst(base) if base in self.key else None

    def _attribute(self, base: object, name: str) -> object:
        if base == VALUE:
            return VALUE
        if isinstance(base, Module):
            return self._module_member(base.name, name)
        if not isinstance(base, Inst):
            return None  # a list's own methods, an unknown
        cls = self._property(base, name)
        if cls is not None:
            return self._property_value(cls)
        for c in self._py_classes(base):
            key = f"{self.key.get(c)}.{name}"
            if f"ep:py:{key}" in self.lift.endpoints:
                got = self._declared(key, key.split(".")[0])
                return Func(got) if key in self.callables else got
        if self.key.get(base.py) == "App.Document":
            return self.cpp_object(DOCUMENT_OBJECT)  # doc.Box: the object of that name
        return None

    def _module_member(self, module: str, name: str) -> object:
        key = f"{module}.{name}"
        usr = self.usr_of_key.get(key) or self._reexport(module, name)
        if usr:
            return Func(self._inst(usr))  # the type: calling it makes one
        if f"ep:py:{key}" in self.modules:
            return Module(key)  # FreeCADGui.Selection: a stub also declares it, as Any
        if key in self.ann or key in self.callables:
            got = self._declared(key, module)
            return Func(got) if key in self.callables else got
        own = self.names.find(key)
        if own in self.returns:
            got = {self.type_of(o) for o in self.returns[own]}
            return Func(got.pop() if len(got) == 1 else None)
        return Module(key)

    def _reexport(self, module: str, name: str) -> str | None:
        """``FreeCAD.Vector`` is ``Base.Vector``: the Base and App types are in FreeCAD."""
        if module not in _REEXPORTS:
            return None
        return self.usr_of_key.get(f"Base.{name}") or self.usr_of_key.get(f"App.{name}")

    # ---- questions ----

    def member(self, origins: list[str] | None, name: str) -> tuple[str, list[str]] | None:
        """See the module docstring. Several origins must all be known; their answers add up."""
        types = [self.type_of(o) for o in origins or []]
        if not types or any(t is None or isinstance(t, (Module, Func)) for t in types):
            if len(types) == 1 and isinstance(types[0], Module):
                return self._module_endpoint(types[0].name, name)
            return None
        answers = [self._member(t, name) for t in types]
        for kind in ("typed", "narrowed"):
            uids = sorted({u for k, us in answers if k == kind for u in us})
            if uids:
                return kind, uids
        return "none", []

    def _module_endpoint(self, module: str, name: str) -> tuple[str, list[str]] | None:
        usr = self.usr_of_key.get(f"{module}.{name}") or self._reexport(module, name)
        uid = f"ep:py:{self.key[usr]}" if usr else f"ep:py:{module}.{name}"
        return ("typed", [uid]) if uid in self.lift.endpoints else None

    def _member(self, t: object, name: str) -> tuple[str, list[str]]:
        if not isinstance(t, Inst):
            return "none", []
        if self._property(t, name) is not None:
            return "typed", [f"ep:fc-prop:{name}"]
        for c in self._py_classes(t):
            uid = f"ep:py:{self.key.get(c)}.{name}"
            if uid in self.lift.endpoints:
                return "typed", [uid]
        if name == "Proxy" and "ep:fc-prop:Proxy" in self.lift.endpoints and self._has_proxy(t):
            return "typed", ["ep:fc-prop:Proxy"]  # a member of the FeaturePythonT template
        cpps, pys = self._derived_classes(t)
        found = {
            f"ep:py:{self.key[c]}.{name}"
            for c in pys
            if f"ep:py:{self.key[c]}.{name}" in self.lift.endpoints
        }
        if any(name in self.prop.get(c, {}) for c in cpps):
            found.add(f"ep:fc-prop:{name}")
        return ("narrowed", sorted(found)) if found else ("none", [])

    def _has_proxy(self, t: Inst) -> bool:
        return any(
            self.qnames.get(c) in (DOCUMENT_OBJECT, VIEW_PROVIDER)
            for c in (self.lineage(t.cpp) if t.cpp else [])
        )

    def _derived_classes(self, t: Inst) -> tuple[set[str], set[str]]:
        """What the object may be beyond its known type: (C++ classes, binding classes) that
        derive from it, and, for a C++ object, the extensions any object can be given."""
        if t not in self._below:
            cpps, pys = set(), self.descendants(t.py) if t.py else set()
            if t.cpp:
                cpps = self.descendants(t.cpp)
                ext = self.by_qname.get(EXTENSION)
                cpps |= self.descendants(ext) if ext else set()
                cpps |= {b for c in list(cpps) for b in self.lineage(c)}
                pys = pys | {f"{c}Py" for c in cpps}
            self._below[t] = cpps, {p for p in pys if p in self.key}
        return self._below[t]
