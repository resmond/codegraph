"""Assemble the source scan: graph inputs (written by the lift) + source text -> ScanResult.

Pure: the caller supplies file contents, so every rule is unit-tested. What it adds on top of
the lift (linkml/freecad_types.yaml, `derived: source-scan`):

  *Python base types      PROPERTY_SOURCE_TEMPLATE(Name, Parent): a type of Parent's kind,
                          python_base, DERIVES_FROM Parent, IMPLEMENTED_BY its code:Type
  abstract                PROPERTY_SOURCE_ABSTRACT
  HAS_VIEW_PROVIDER       getViewProviderName() strings (graph gives the span), plus
                          template<> specialisations; inherited down DERIVES_FROM otherwise
  DECLARES_PROPERTY       group / doc from ADD_PROPERTY_TYPE in the type's constructors
  Python feature types    proxy classes with addProperty calls: DocumentObjectType
                          {origin: python}, their properties, DERIVES_FROM other proxies,
                          BASED_ON the addObject type they are created with
  CREATES                 code that makes objects of a type by its name (creates.py), from the
                          innermost function around it, or the module
  Workbench               InitGui.py registrations; GUI_CLASS, IMPLEMENTED_BY, PROVIDES_TYPE
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from codegraph_schema import module_of

from .creates import Creation, cpp_creations, py_creations, used_namespaces
from .scan_cpp import (
    property_macros,
    source_macros,
    type_names_returned,
    view_provider_specialisations,
)
from .scan_py import ModuleScan, scan_module


@dataclass(frozen=True)
class Span:
    qname: str  # Function qname, e.g. PartDesign::Pad::getViewProviderName
    file: str
    line: int
    end: int


@dataclass
class GraphInputs:
    labels: dict[str, str]  # type_name -> label (from the lift)
    parents: dict[str, list[str]]  # type_name -> DERIVES_FROM targets
    type_files: dict[str, str]  # type_name -> declaring file (for module / PROVIDES_TYPE)
    vp_functions: list[Span]  # defined getViewProviderName functions
    constructors: dict[str, list[Span]]  # type_name -> its defined constructors
    class_usr: dict[str, str]  # Class qname -> usr (defined)
    type_usr: dict[str, str]  # Type (typedef) qname -> usr
    pyclass_ids: set[str]
    pymodule_files: list[str]  # .py files codegraph knows
    fields: dict[str, dict[str, str]] = field(default_factory=dict)
    # type_name -> {property name: property type}, the lift's DECLARES_PROPERTY
    functions: dict[str, list[tuple[int, int, str, str]]] = field(default_factory=dict)
    # file -> (line, end, uid, qname or id) of the functions defined in it, both languages
    modules: dict[str, str] = field(default_factory=dict)  # .py file -> its PyModule's uid


@dataclass
class ScanResult:
    new_types: list[tuple[str, dict]] = field(default_factory=list)  # (label, props)
    implemented_by: list[tuple[str, str, str, str]] = field(default_factory=list)
    # (label, type_name, "Symbol"|"PyClass", usr|id)
    derives: list[tuple[str, str, str]] = field(default_factory=list)
    abstract: list[tuple[str, str]] = field(default_factory=list)
    view_providers: list[tuple[str, str, bool, bool]] = field(default_factory=list)
    # (object type, view-provider type, inherited, conditional)
    property_docs: list[tuple[str, str, str, str | None, str | None]] = field(default_factory=list)
    # (label, owner, property name, group, doc)
    registered: list[tuple[str, str, str, str, str | None, str | None, str]] = field(
        default_factory=list
    )  # (label, type, property name, property type, group, doc, field_in): a constructor
    # registering a field its class inherits (ADD_PROPERTY_TYPE adds to *this* class's table)
    py_properties: list[tuple[str, str, str, str | None, str | None]] = field(default_factory=list)
    # (proxy type, property name, property type, group, doc)
    based_on: list[tuple[str, str]] = field(default_factory=list)
    workbenches: list[dict] = field(default_factory=list)
    gui_class: list[tuple[str, str]] = field(default_factory=list)  # (workbench, usr)
    provides: list[tuple[str, str]] = field(default_factory=list)  # (workbench, type)
    creates: dict[tuple[str, str, str], list[str]] = field(default_factory=dict)
    # (uid of the function or module, type, how) -> file:line:col
    unknown_types: dict[str, list[str]] = field(default_factory=dict)
    # a name code creates objects by that is no object type -> file:line:col
    outside: list[tuple[str, str]] = field(default_factory=list)
    # (type, file:line:col) created where the graph has no function or module
    unmatched: dict[str, int] = field(default_factory=dict)

    def miss(self, key: str) -> None:
        self.unmatched[key] = self.unmatched.get(key, 0) + 1

    def counts(self) -> dict[str, int]:
        return {
            "new types": len(self.new_types),
            "abstract": len(self.abstract),
            "HAS_VIEW_PROVIDER": len(self.view_providers),
            "  of which inherited": sum(1 for v in self.view_providers if v[2]),
            "property group/doc": len(self.property_docs),
            "inherited fields registered": len(self.registered),
            "Python properties": len(self.py_properties),
            "BASED_ON": len(self.based_on),
            "CREATES": len(self.creates),
            "Workbench": len(self.workbenches),
            "GUI_CLASS": len(self.gui_class),
            "PROVIDES_TYPE": len(self.provides),
        }


def _field_owner(type_name: str, name: str, g: GraphInputs) -> str | None:
    """Nearest ancestor (DERIVES_FROM) whose fields include ``name``."""
    seen, todo = {type_name}, list(g.parents.get(type_name, []))
    while todo:
        t = todo.pop(0)
        if t in seen:
            continue
        seen.add(t)
        if name in g.fields.get(t, {}):
            return t
        todo.extend(g.parents.get(t, []))
    return None


def _around(spans: list[tuple[int, int, str, str]], line: int) -> tuple[str, str] | None:
    """(uid, name) of the innermost function over a line: of those, the one that starts last."""
    over = [s for s in spans if s[0] <= line <= s[1]]
    return max(over, key=lambda s: (s[0], -s[1], s[2]))[2:] if over else None


def _written_type(written: str, inside: str, used: list[str], labels: dict) -> str | None:
    """The object type a name means inside a function: C++ leaves out its own namespaces
    and those the file names in a `using namespace`."""
    scope = inside.split("::")[:-1]
    names = ["::".join([*scope[:n], written]) for n in range(len(scope), -1, -1)]
    names += [f"{space}::{written}" for space in used]
    return next((n for n in names if labels.get(n) == "DocumentObjectType"), None)


def _creates(
    r: ScanResult,
    g: GraphInputs,
    labels: dict[str, str],
    path: str,
    found: list[Creation],
    used: list[str],
) -> None:
    for c in found:
        site = f"{path}:{c.line}:{c.col}"
        holder = _around(g.functions.get(path, []), c.line)
        if c.how == "template":
            type_name = _written_type(c.type, holder[1] if holder else "", used, labels)
        else:
            type_name = c.type if labels.get(c.type) == "DocumentObjectType" else None
        if not type_name:
            r.unknown_types.setdefault(c.type, []).append(site)
            r.miss("created type is not an object type")
            continue
        uid = holder[0] if holder else g.modules.get(path)
        if uid:
            r.creates.setdefault((uid, type_name, c.how), []).append(site)
        else:
            r.outside.append((type_name, site))
            r.miss("object created outside any function")


def _lines(text: str, span: Span) -> str:
    return "\n".join(text.splitlines()[span.line - 1 : span.end])


def build_scan(
    g: GraphInputs,
    read: Callable[[str], str | None],
    macro_files: Iterable[str],
) -> ScanResult:
    """``read(rel_path)`` returns a file's text (None if missing); ``macro_files`` are the C++
    files to search for registration macros and template<> specialisations."""
    macro_files = list(macro_files)
    r = ScanResult()
    labels = dict(g.labels)

    # --- *Python bases and abstract types (registration macros) ---------------------------
    vp_names: dict[str, list[str]] = {}
    for path in macro_files:
        text = read(path) or ""
        if "PROPERTY_SOURCE" in text:
            for m in source_macros(text):
                if m.abstract and m.name in labels:
                    r.abstract.append((labels[m.name], m.name))
                elif m.template and m.name not in labels:
                    label = labels.get(m.parent)
                    if not label:
                        r.miss("template parent not a type")
                        continue
                    labels[m.name] = label
                    props = {
                        "type_name": m.name,
                        "origin": "cpp",
                        "python_base": True,
                        "source": "scan",
                    }
                    r.new_types.append((label, props))
                    r.derives.append((label, m.name, m.parent))
                    usr = g.type_usr.get(m.name) or g.class_usr.get(m.name)
                    if usr:
                        r.implemented_by.append((label, m.name, "Symbol", usr))
                    else:
                        r.miss("template type not in graph")
        if "getViewProviderName" in text:
            for owner, names in view_provider_specialisations(text).items():
                vp_names.setdefault(owner, []).extend(names)

    # --- getViewProviderName() overrides (spans from the graph) ---------------------------
    for fn in g.vp_functions:
        owner = fn.qname.rsplit("::", 1)[0]
        if labels.get(owner) != "DocumentObjectType":
            r.miss("getViewProviderName owner not an object type")
            continue
        text = read(fn.file)
        if text is None:
            r.miss("source file missing")
            continue
        vp_names.setdefault(owner, []).extend(type_names_returned(_lines(text, fn)))

    explicit: dict[str, list[str]] = {}
    for owner, names in vp_names.items():
        names = [n for n in dict.fromkeys(names)]
        known = [n for n in names if labels.get(n) == "ViewProviderType"]
        if len(known) < len(names):
            r.unmatched["view-provider name not a type"] = (
                r.unmatched.get("view-provider name not a type", 0) + len(names) - len(known)
            )
        if known and labels.get(owner) == "DocumentObjectType":
            explicit[owner] = known
    for owner, names in explicit.items():
        for n in names:
            r.view_providers.append((owner, n, False, len(names) > 1))
    parents = dict(g.parents)
    parents.update({t: [p] for _, t, p in r.derives})
    for t, label in labels.items():
        if label != "DocumentObjectType" or t in explicit:
            continue
        seen, todo = {t}, list(parents.get(t, []))
        while todo:
            p = todo.pop(0)
            if p in seen:
                continue
            seen.add(p)
            if p in explicit:
                for n in explicit[p]:
                    r.view_providers.append((t, n, True, len(explicit[p]) > 1))
                break
            todo.extend(parents.get(p, []))

    # --- property group / doc from constructors -------------------------------------------
    for type_name, spans in g.constructors.items():
        label = labels.get(type_name)
        for span in spans:
            text = read(span.file)
            if text is None:
                r.miss("source file missing")
                continue
            for pm in property_macros(_lines(text, span)):
                if pm.name in g.fields.get(type_name, {}):
                    r.property_docs.append((label, type_name, pm.name, pm.group, pm.doc))
                elif owner := _field_owner(type_name, pm.name, g):
                    ptype = g.fields[owner][pm.name]
                    r.registered.append((label, type_name, pm.name, ptype, pm.group, pm.doc, owner))
                else:
                    r.miss("property macro without a field")

    # --- Python: workbenches, feature proxies, base types ---------------------------------
    scans: list[ModuleScan] = []
    init_gui: set[int] = set()  # indexes of scans from InitGui.py files
    for path in g.pymodule_files:
        text = read(path)
        if text is None:
            continue
        try:
            scans.append(scan_module(text, path))
        except SyntaxError:
            r.miss("python syntax error")
            continue
        if path.endswith("/InitGui.py"):
            init_gui.add(len(scans) - 1)
    by_simple: dict[str, list[str]] = {}
    for s in scans:
        for cid in s.proxies:
            by_simple.setdefault(cid.rsplit(".", 1)[-1], []).append(cid)

    def resolve(simple: str) -> str | None:
        ids = by_simple.get(simple, [])
        return ids[0] if len(ids) == 1 else None

    for s in scans:
        for cid, bases in s.proxies.items():
            labels[cid] = "DocumentObjectType"
            r.new_types.append(
                ("DocumentObjectType", {"type_name": cid, "origin": "python", "source": "scan"})
            )
            if cid in g.pyclass_ids:
                r.implemented_by.append(("DocumentObjectType", cid, "PyClass", cid))
            else:
                r.miss("proxy class not a PyClass")
            for b in bases:
                if (pid := resolve(b)) and pid != cid:
                    r.derives.append(("DocumentObjectType", cid, pid))
        for p in s.properties:
            if labels.get(p.type) == "PropertyType":
                r.py_properties.append((p.owner, p.name, p.type, p.group, p.doc))
            else:
                r.miss("python property type not a type")
    for s in scans:
        for base_type, simple in s.instantiations:
            cid = resolve(simple)
            if cid and labels.get(base_type) == "DocumentObjectType":
                r.based_on.append((cid, base_type))
    r.based_on = list(dict.fromkeys(r.based_on))

    # --- objects created by type name (after every type is known) ---------------------------
    for path in macro_files:
        text = read(path) or ""
        if "Object" in text:
            _creates(r, g, labels, path, cpp_creations(text), used_namespaces(text))
    for path in g.pymodule_files:
        text = read(path) or ""
        if "Object" in text:
            try:
                _creates(r, g, labels, path, py_creations(text), [])
            except SyntaxError:
                continue  # counted above

    # --- workbenches -------------------------------------------------------------------------
    # Module of each object type: C++ from its declaring file; Python from its class id
    # (Mod.<Name>.... -> Mod/<Name>, the same rule codegraph's module_of applies to paths).
    type_module = {t: module_of(f) for t, f in g.type_files.items() if f}
    type_module |= {
        t: "Mod/" + t.split(".")[1] for t, label in labels.items() if t.startswith("Mod.")
    }
    # FreeCAD loads workbenches from modules' InitGui.py; registrations elsewhere (embedding
    # examples, tests) are not workbenches of this build. Names are FreeCAD's keys: keep one.
    seen_wb: set[str] = set()
    for i, s in enumerate(scans):
        if i not in init_gui:
            continue
        for wb in s.workbenches:
            if wb.name in seen_wb:
                r.miss("duplicate workbench name")
                continue
            seen_wb.add(wb.name)
            module = "Mod/" + wb.class_id.split(".")[1] if wb.class_id.startswith("Mod.") else ""
            r.workbenches.append(
                {
                    "name": wb.name,
                    "menu_text": wb.menu_text,
                    "gui_class_name": wb.gui_class_name,
                    "module": module,
                    "init_class": wb.class_id,
                }
            )
            if wb.class_id in g.pyclass_ids:
                r.implemented_by.append(("Workbench", wb.name, "PyClass", wb.class_id))
            if wb.gui_class_name and wb.gui_class_name != "Gui::PythonWorkbench":
                if usr := g.class_usr.get(wb.gui_class_name):
                    r.gui_class.append((wb.name, usr))
                else:
                    r.miss("workbench gui class not in graph")
            for t, m in type_module.items():
                if m == module and labels.get(t) == "DocumentObjectType":
                    r.provides.append((wb.name, t))
    return r
