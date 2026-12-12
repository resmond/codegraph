"""Pure parsers for FreeCAD's Python registration idioms (ast; text in, facts out).

* Workbenches: ``Gui.addWorkbench(X)`` / ``addWorkbench(X())`` in an InitGui.py, with the
  class's ``GetClassName()`` return value and ``MenuText``.
* Feature proxies: classes whose methods call ``<obj>.addProperty("App::Property...", name,
  group, doc)``. View-provider proxies (classes with attach / getIcon / updateData / onChanged
  on a view object ...) are reported separately and not treated as object types; unit test
  classes are left out.
* Base types: a function that calls ``<doc>.addObject("<Type>", ...)`` and instantiates a
  proxy class -> that proxy is based on <Type> (e.g. Draft's Rectangle on
  Part::Part2DObjectPython).

Class ids follow codegraph's PyClass ids: the file path under src/ with dots, then the class
qualified name (Mod.Draft.draftobjects.rectangle.Rectangle).
"""

from __future__ import annotations

import ast
import warnings
from dataclasses import dataclass, field

# Methods that only view-provider proxies have (App proxies have execute / onChanged(obj, p)).
VIEW_PROVIDER_METHODS = {
    "attach",
    "getIcon",
    "updateData",
    "claimChildren",
    "setEdit",
    "unsetEdit",
    "getDisplayModes",
    "getDefaultDisplayMode",
    "doubleClicked",
}

# A test case calls addProperty on the objects it makes; it is not a feature itself.
TEST_CASE_BASES = ("TestCase", "TestBase")


@dataclass(frozen=True)
class Workbench:
    name: str
    class_id: str
    gui_class_name: str | None
    menu_text: str | None


@dataclass(frozen=True)
class PyProperty:
    owner: str  # PyClass id
    type: str
    name: str
    group: str | None
    doc: str | None


@dataclass
class ModuleScan:
    workbenches: list[Workbench] = field(default_factory=list)
    proxies: dict[str, list[str]] = field(default_factory=dict)  # class id -> base simple names
    view_provider_proxies: set[str] = field(default_factory=set)
    properties: list[PyProperty] = field(default_factory=list)
    instantiations: list[tuple[str, str]] = field(default_factory=list)  # (addObject type, class)
    classes: dict[str, str] = field(default_factory=dict)  # simple name -> class id (this module)


def module_id(rel_path: str) -> str:
    """'src/Mod/Draft/draftobjects/rectangle.py' -> 'Mod.Draft.draftobjects.rectangle'."""
    p = rel_path.removeprefix("src/").removesuffix(".py")
    return p.replace("/", ".")


def _str(node: ast.AST | None) -> str | None:
    """A string constant, or the last string argument of a call such as translate("ctx", "x")
    or QT_TRANSLATE_NOOP("ctx", "x")."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Call):
        strs = [
            a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)
        ]
        return strs[-1] if strs else None
    return None


def _callee(node: ast.Call) -> str:
    f = node.func
    return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""


def _base_name(b: ast.expr) -> str:
    return b.attr if isinstance(b, ast.Attribute) else b.id if isinstance(b, ast.Name) else ""


def scan_module(source: str, rel_path: str) -> ModuleScan:
    with warnings.catch_warnings():  # old escape sequences in some FreeCAD scripts
        warnings.simplefilter("ignore", SyntaxWarning)
        tree = ast.parse(source, filename=rel_path)
    mod = module_id(rel_path)
    out = ModuleScan()
    menu: dict[str, str] = {}
    gui_name: dict[str, str] = {}

    def visit_class(cls: ast.ClassDef, prefix: str) -> None:
        cid = f"{mod}.{prefix}{cls.name}"
        out.classes.setdefault(cls.name, cid)
        methods = {n.name for n in cls.body if isinstance(n, ast.FunctionDef)}
        props: list[PyProperty] = []
        for node in ast.walk(cls):
            if (
                isinstance(node, ast.Call)
                and _callee(node) == "addProperty"
                and len(node.args) >= 2
            ):
                ptype, pname = _str(node.args[0]), _str(node.args[1])
                if ptype and pname and ptype.startswith(("App::Property", "Part::Property")):
                    group = _str(node.args[2]) if len(node.args) > 2 else None
                    doc = _str(node.args[3]) if len(node.args) > 3 else None
                    props.append(PyProperty(cid, ptype, pname, group, doc))
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Attribute | ast.Name) and _base_name(t) == "MenuText":
                        if (v := _str(node.value)) is not None:
                            menu.setdefault(cid, v)
            if isinstance(node, ast.FunctionDef) and node.name == "GetClassName":
                for r in ast.walk(node):
                    if isinstance(r, ast.Return) and (v := _str(r.value)):
                        gui_name.setdefault(cid, v)
        if props and not any(_base_name(b).endswith(TEST_CASE_BASES) for b in cls.bases):
            if methods & VIEW_PROVIDER_METHODS:
                out.view_provider_proxies.add(cid)
            else:
                out.proxies[cid] = [_base_name(b) for b in cls.bases]
                out.properties.extend(props)
        for n in cls.body:
            if isinstance(n, ast.ClassDef):
                visit_class(n, f"{prefix}{cls.name}.")

    for n in tree.body:
        if isinstance(n, ast.ClassDef):
            visit_class(n, "")

    # Function-level: addObject("<Type>") together with a call that instantiates a class.
    for fn in ast.walk(tree):
        if not isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        types, called = [], []
        for node in ast.walk(fn):
            if isinstance(node, ast.Call):
                name = _callee(node)
                if name == "addObject" and node.args and (t := _str(node.args[0])):
                    types.append(t)
                elif name and name[0].isupper():
                    called.append(name)
        for t in dict.fromkeys(types):
            for c in dict.fromkeys(called):
                out.instantiations.append((t, c))

    # Registrations: addWorkbench(X) or addWorkbench(X()).
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _callee(node) == "addWorkbench" and node.args:
            a = node.args[0]
            a = a.func if isinstance(a, ast.Call) else a
            name = _base_name(a)
            cid = out.classes.get(name)
            if cid:
                out.workbenches.append(Workbench(name, cid, gui_name.get(cid), menu.get(cid)))
    return out
