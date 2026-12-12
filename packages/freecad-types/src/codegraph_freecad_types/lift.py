"""Pure rules: codegraph class facts -> FreeCAD types. No I/O, so every rule is unit-tested.

A class is a type of kind K if it is K's root class or derives from it (transitively), it is
defined (``def``), and it is not a class template. Rules found against FreeCAD 226841e6cd:

* Extension types are classes deriving from App::Extension that are neither document objects
  nor view providers: objects and view providers *use* extensions by inheriting from them, so
  "derives from App::Extension" alone over-counts (295 classes vs 44 extension types).
* A base that is a template instantiation is recorded by codegraph as an External node named
  after the template (e.g. App::PropertyListsT); it is bridged to the defined class template of
  that name. Some instantiations are Class nodes of their own, without the template's bases:
  those go on at the template too, and are never types themselves. Bases that clang cannot
  resolve because they are template parameters are supplied by TEMPLATE_DEFAULT_BASES (FreeCAD
  knowledge, kept explicit and small).
* Field types are spelled as written: unqualified inside a namespace (``PropertyString`` in
  namespace App) and sometimes with const / reference. They are resolved against the owning
  class's enclosing namespaces.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

ROOTS = {
    "DocumentObjectType": "App::DocumentObject",
    "ViewProviderType": "Gui::ViewProvider",
    "PropertyType": "App::Property",
    "ExtensionType": "App::Extension",
}
GUI_EXTENSION_ROOT = "Gui::ViewProviderExtension"
TEMPLATE_KINDS = {"CLASS_TEMPLATE", "CLASS_TEMPLATE_PARTIAL_SPECIALIZATION"}
# Base classes given as a template parameter cannot be resolved by clang at the template's
# definition; these are FreeCAD's defaults (template <..., class ParentT = PropertyLists>).
TEMPLATE_DEFAULT_BASES = {"App::PropertyListsT": ("App::PropertyLists",)}
# Kinds whose members can declare properties (property containers).
CONTAINER_LABELS = ("DocumentObjectType", "ExtensionType", "ViewProviderType")


@dataclass(frozen=True)
class ClassFact:
    usr: str
    qname: str
    kind: str
    defined: bool


@dataclass(frozen=True)
class InheritsFact:
    sub: str  # usr of the deriving class
    base_usr: str | None  # usr when the base is a Class node
    base_name: str  # qname (Class) or name (External)


@dataclass(frozen=True)
class FieldFact:
    owner: str  # usr of the class
    name: str
    type: str


@dataclass
class Lift:
    types: dict[str, dict[str, dict]] = field(
        default_factory=lambda: {label: {} for label in ROOTS}
    )  # label -> type_name -> node properties
    usr_of: dict[tuple[str, str], str] = field(default_factory=dict)  # (label, name) -> usr
    derives: list[tuple[str, str, str]] = field(default_factory=list)  # label, sub, base
    extensions: list[tuple[str, str, str]] = field(default_factory=list)  # label, owner, ext
    properties: list[tuple[str, str, str, str]] = field(
        default_factory=list
    )  # label, owner, property name, property type
    unresolved_property_fields: int = 0

    def counts(self) -> dict[str, int]:
        c = {label: len(t) for label, t in self.types.items()}
        c["DERIVES_FROM"] = len(self.derives)
        c["HAS_EXTENSION"] = len(self.extensions)
        c["DECLARES_PROPERTY"] = len(self.properties)
        c["IMPLEMENTED_BY"] = len(self.usr_of)
        return c


def _clean_type(spelling: str) -> str:
    t = spelling.replace("const ", "").replace("volatile ", "").strip()
    return t.rstrip("&* ").strip()


def _namespaces(qname: str) -> list[str]:
    """'A::B::C' -> ['A::B::', 'A::', ''] (enclosing scopes, innermost first)."""
    parts = qname.split("::")[:-1]
    return ["::".join(parts[:i]) + "::" for i in range(len(parts), 0, -1)] + [""]


def build_lift(
    classes: Iterable[ClassFact], inherits: Iterable[InheritsFact], fields: Iterable[FieldFact]
) -> Lift:
    classes = {c.usr: c for c in classes}
    # One defined class per qname (codegraph keeps one node per USR; prefer a definition).
    by_qname: dict[str, str] = {}
    for c in sorted(classes.values(), key=lambda c: (not c.defined, c.usr)):
        by_qname.setdefault(c.qname, c.usr)
    templates = {c.qname: c.usr for c in classes.values() if c.kind in TEMPLATE_KINDS}

    bases: dict[str, list[str]] = {}
    for e in inherits:
        b = e.base_usr if e.base_usr in classes else templates.get(e.base_name)
        if b:
            bases.setdefault(e.sub, []).append(b)
    for tmpl, defaults in TEMPLATE_DEFAULT_BASES.items():
        if tmpl in templates:
            for d in defaults:
                if d in by_qname:
                    bases.setdefault(templates[tmpl], []).append(by_qname[d])

    instances = {
        c.usr for c in classes.values() if c.qname in templates and c.kind not in TEMPLATE_KINDS
    }
    for u in instances:
        if not bases.get(u):
            bases[u] = [templates[classes[u].qname]]

    memo: dict[str, frozenset[str]] = {}

    def ancestors(u: str, seen: frozenset[str] = frozenset()) -> frozenset[str]:
        if u in memo:
            return memo[u]
        out: set[str] = set()
        for b in bases.get(u, ()):
            if b not in seen:
                out.add(b)
                out |= ancestors(b, seen | {u})
        memo[u] = frozenset(out)
        return memo[u]

    roots = {label: by_qname.get(q) for label, q in ROOTS.items()}
    gui_ext_root = by_qname.get(GUI_EXTENSION_ROOT)

    def is_kind(u: str, label: str) -> bool:
        r = roots[label]
        return r is not None and (u == r or r in ancestors(u))

    lift = Lift()
    label_of: dict[str, str] = {}
    for u, c in classes.items():
        if not c.defined or c.kind in TEMPLATE_KINDS or u in instances or by_qname[c.qname] != u:
            continue
        if is_kind(u, "DocumentObjectType"):
            label = "DocumentObjectType"
        elif is_kind(u, "ViewProviderType"):
            label = "ViewProviderType"
        elif is_kind(u, "PropertyType"):
            label = "PropertyType"
        elif is_kind(u, "ExtensionType"):
            label = "ExtensionType"
        else:
            continue
        props: dict = {"type_name": c.qname, "origin": "cpp"}
        if label == "ExtensionType":
            props["layer"] = (
                "gui"
                if gui_ext_root and (u == gui_ext_root or gui_ext_root in ancestors(u))
                else "app"
            )
        lift.types[label][c.qname] = props
        lift.usr_of[(label, c.qname)] = u
        label_of[u] = label

    def typed_bases(u: str) -> list[str]:
        """Nearest bases that are types, looking through untyped intermediates (templates)."""
        out, stack, seen = [], list(bases.get(u, ())), {u}
        while stack:
            b = stack.pop()
            if b in seen:
                continue
            seen.add(b)
            if b in label_of:
                out.append(b)
            else:
                stack.extend(bases.get(b, ()))
        return out

    for u, label in label_of.items():
        name = classes[u].qname
        for b in sorted(set(typed_bases(u))):
            bl, bname = label_of[b], classes[b].qname
            if bl == label:
                lift.derives.append((label, name, bname))
            elif bl == "ExtensionType" and label in ("DocumentObjectType", "ViewProviderType"):
                lift.extensions.append((label, name, bname))

    property_types = lift.types["PropertyType"]
    for f in fields:
        label = label_of.get(f.owner)
        if label not in CONTAINER_LABELS:
            continue
        t = _clean_type(f.type)
        owner = classes[f.owner].qname
        resolved = next(
            (ns + t for ns in _namespaces(owner) if ns + t in property_types),
            t if t in property_types else None,
        )
        if resolved:
            lift.properties.append((label, owner, f.name, resolved))
        elif "Property" in t:
            lift.unresolved_property_fields += 1
    return lift
