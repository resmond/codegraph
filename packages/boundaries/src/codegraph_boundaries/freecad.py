"""FreeCAD's other ways across the Python/C++ boundary (docs/boundaries.md section 3).

Pure rules, like ``rules.py``:
- ``property_endpoints`` / ``attribute_uses``: a C++ member of type ``App::Property*`` is an
  attribute of the Python object (``obj.Length``): endpoint ``fc-prop:<name>``. Python reads and
  writes of other objects' attributes join to it, and to the binding tables' attributes;
- ``proxy_callbacks``: C++ calls methods of a feature's Python proxy by name (the
  ``FC_PY_ELEMENT`` lists of ``FeaturePython.h`` and ``ViewProviderFeaturePython.h``);
- ``code_strings``: Python source inside C++ string literals (``doCommand``, ``runString``,
  ``cmdAppObjectArgs``), parsed with ``ast``; its calls and attribute accesses are uses by the
  C++ function.
"""

from __future__ import annotations

import ast
import re
from collections import defaultdict

from .rules import BUILTIN_METHODS, MAX_NAME_CANDIDATES, TRUST_RANK, Lift

# ---- properties -------------------------------------------------------------------------------

_PROPERTY_TYPE = re.compile(r"^(?:\w+::)*Property[A-Z]\w*$")


def property_endpoints(lift: Lift, fields: list[dict], boundary: str) -> None:
    """``fields``: ``sym`` records of C++ fields. One endpoint per property name; every class
    that has a member of that name implements it."""
    by_name: dict[str, list[dict]] = defaultdict(list)
    for f in fields:
        if _PROPERTY_TYPE.match(f.get("type") or "") and not f["name"].startswith("_"):
            by_name[f["name"]].append(f)
    for name, members in sorted(by_name.items()):
        ep = lift.endpoint("fc-prop", name, "property", boundary)
        for m in members:
            lift.link(
                "IMPLEMENTS",
                "Symbol",
                m["usr"],
                ep.uid,
                mechanism="name-registry",
                evidence=[f"{m['file']}:{m['line']}"],
                trust="exact",
                role="field",
                candidates=len(members),
            )


class _Uses:
    """USES links collected per (source, endpoint, role)."""

    def __init__(self, mechanism: str | None = None) -> None:
        self.mechanism = mechanism
        self.agg: dict[tuple[str, str, str, str], dict] = {}

    def add(self, label, src, uid, role, sites, trust, candidates=1) -> None:
        a = self.agg.setdefault(
            (label, src, uid, role), {"n": 0, "evidence": [], "trust": trust, "c": candidates}
        )
        a["n"] += len(sites)
        a["evidence"] = (a["evidence"] + sites)[:20]
        if TRUST_RANK[trust] < TRUST_RANK[a["trust"]]:
            a["trust"], a["c"] = trust, candidates

    def write(self, lift: Lift) -> None:
        for (label, src, uid, role), a in self.agg.items():
            by_name = uid.startswith("ep:fc-prop:")
            lift.link(
                "USES",
                label,
                src,
                uid,
                role=role,
                mechanism=self.mechanism or ("name-registry" if by_name else "binding-table"),
                evidence=a["evidence"],
                trust=a["trust"],
                n=a["n"],
                candidates=a["c"],
            )


def _attribute_index(lift: Lift) -> dict[str, list[str]]:
    """attribute name -> the endpoints it may be (binding-table attributes and properties)."""
    out: dict[str, list[str]] = defaultdict(list)
    for uid, ep in lift.endpoints.items():
        if ep.scheme == "py" and ep.kind == "attribute":
            out[ep.key.rsplit(".", 1)[-1]].append(uid)
        elif ep.scheme == "fc-prop":
            out[ep.key].append(uid)
    return out


def attribute_uses(
    lift: Lift,
    pyattrs: list[dict],
    labels: dict[str, str],
    files: dict[str, str],
    types=None,
) -> None:
    """``obj.Length = 5`` / ``x = obj.Shape``. With a known receiver (``types``, a
    types.TypeModel) the link goes to that type's member (``typed``) or to members of derived
    types (``pattern``); otherwise by name, with at most MAX_NAME_CANDIDATES endpoints.
    ``pyattrs`` excludes ``self`` / ``cls`` bases."""
    index, uses = _attribute_index(lift), _Uses()
    for r in pyattrs:
        if r["src"] not in labels:
            continue
        kind = "writes" if r["write"] else "reads"
        sites = [f"{files.get(r['src'], '?')}:{n}" for n in r["lines"]]
        known = types.member(r.get("recv"), r["name"]) if types else None
        if known:
            how, hits = known
            lift.notes[f"attribute_{kind}_{how}"] += 1
            if how == "typed":
                for uid in hits:
                    uses.add(labels[r["src"]], r["src"], uid, kind, sites, "typed")
                continue
        else:
            hits = index.get(r["name"], [])
        if not hits or r["name"] in BUILTIN_METHODS:
            continue
        if len(hits) > MAX_NAME_CANDIDATES:
            lift.notes[f"attribute_{kind}_too_many_candidates"] += 1
            continue
        for uid in hits:
            uses.add(labels[r["src"]], r["src"], uid, kind, sites, "pattern", len(hits))
        if not known:
            lift.notes[f"attribute_{kind}_by_name"] += 1
    uses.write(lift)


# ---- proxies ----------------------------------------------------------------------------------

_ELEMENT = re.compile(r"^\s*FC_PY_ELEMENT\((\w+)\)", re.M)


def proxy_classes(pyattrs: list[dict], bases: dict[str, list[str]]) -> set[str]:
    """Classes whose instances become a proxy: a method assigns some object's ``Proxy``
    (``obj.Proxy = self``), or a project base's does."""
    direct = {r["cls"] for r in pyattrs if r["write"] and r["name"] == "Proxy" and r.get("cls")}
    # `import ArchComponent` names a base `ArchComponent.Component`; its id is
    # `Mod.BIM.ArchComponent.Component`: match by dotted suffix when only one class has it
    suffix: dict[str, set[str]] = defaultdict(set)
    for c in bases:
        parts = c.split(".")
        for i in range(len(parts) - 1):
            suffix[".".join(parts[i:])].add(c)
    resolved = {
        c: {next(iter(suffix[b])) for b in bs if len(suffix.get(b, ())) == 1}
        for c, bs in bases.items()
    }
    out = set(direct)
    grew = True
    while grew:
        new = {c for c, bs in resolved.items() if c not in out and bs & out}
        out |= new
        grew = bool(new)
    return out


def proxy_callbacks(
    lift: Lift,
    headers: dict[str, str],
    callers: dict[str, dict],
    proxies: set[str],
    py_methods: dict[str, list[str]],
    boundary: str,
) -> dict[str, list[str]]:
    """Returns each proxy class with the prefixes it was linked to.

    ``headers``: endpoint prefix (``App.FeaturePython``) -> header text with its
    ``FC_PY_ELEMENT`` list. ``callers``: ``<prefix>.<name>`` -> ``sym`` record of the C++ method
    that makes the call. A proxy class is taken as a view provider when its name says so or it
    has methods only the view list names, and otherwise as a feature."""
    names = {prefix: set(_ELEMENT.findall(text)) for prefix, text in headers.items()}
    methods: dict[str, dict[str, str]] = defaultdict(dict)  # class -> method name -> id
    wanted = set().union(*names.values()) if names else set()
    for name in wanted:
        for fid in py_methods.get(name, []):
            cls = fid.rsplit(".", 1)[0]
            if cls in proxies:
                methods[cls][name] = fid
    for prefix, elements in sorted(names.items()):
        for name in sorted(elements):
            ep = lift.endpoint("py-callback", f"{prefix}.{name}", "method", boundary)
            sym = callers.get(ep.key)
            if sym is None:
                lift.notes["proxy_caller_not_found"] += 1
                continue
            lift.link(
                "USES",
                "Symbol",
                sym["usr"],
                ep.uid,
                role="calls",
                mechanism="name-registry",
                evidence=[f"{sym['file']}:{sym['line']}"],
                trust="exact",
                n=1,
            )
    kinds: dict[str, list[str]] = {}
    for cls, found in sorted(methods.items()):
        only = {
            p: sum(n in e and all(n not in o for q, o in names.items() if q != p) for n in found)
            for p, e in names.items()
        }
        view = [p for p in names if "ViewProvider" in p]
        if "ViewProvider" in cls.rsplit(".", 1)[-1]:
            chosen = view
        else:
            best = max(only.values())
            chosen = [p for p, n in only.items() if n == best]  # a tie: both are possible
        kinds[cls] = chosen
        for prefix in chosen:
            for name, fid in sorted(found.items()):
                if name in names[prefix]:
                    lift.link(
                        "IMPLEMENTS",
                        "PyFunc",
                        fid,
                        f"ep:py-callback:{prefix}.{name}",
                        mechanism="name-registry",
                        trust="exact" if len(chosen) == 1 else "pattern",
                        candidates=len(chosen),
                        role="call",
                    )
                    lift.notes["proxy_methods"] += 1
    lift.notes["proxy_classes"] = len(methods)
    return kinds


# which callbacks C++ gives the object, or the view provider, as the first argument
_OBJECT_ARG = frozenset(
    "execute mustExecute onBeforeChange onBeforeChangeLabel onChanged onDocumentRestored"
    " unsetupObject getViewProviderName getSubObject getSubObjects getLinkedObject"
    " allowDuplicateLabel canLoadPartial".split()
)
_VIEW_ARG = frozenset(
    "attach onChanged setEdit unsetEdit doubleClicked setupContextMenu getDisplayModes"
    " onDelete".split()
)
_PARAM = re.compile(r"^_param_\('([^']+)', '[^']+', (\d+)\)$")


def proxy_params(
    kinds: dict[str, list[str]], pyattrs: list[dict], py_methods: dict[str, list[str]]
) -> dict[tuple[str, int], str]:
    """(function id, position) -> the C++ class of the object passed there: the first argument
    of the callbacks, and the parameter whose ``Proxy`` the function sets. Only for classes that
    are one kind of proxy."""
    of = {"App": "App::DocumentObject", "Gui": "Gui::ViewProviderDocumentObject"}
    side = {c: ps[0].split(".")[0] for c, ps in kinds.items() if len(ps) == 1}
    out: dict[tuple[str, int], str] = {}
    for name in _OBJECT_ARG | _VIEW_ARG | {"updateData"}:
        for fid in py_methods.get(name, []):
            s = side.get(fid.rsplit(".", 1)[0])
            if name == "updateData" and s == "Gui":
                out[(fid, 1)] = of["App"]
            elif (s == "App" and name in _OBJECT_ARG) or (s == "Gui" and name in _VIEW_ARG):
                out[(fid, 1)] = of[s]
    for r in pyattrs:
        s = side.get(r.get("cls") or "")
        if r["write"] and r["name"] == "Proxy" and s:
            for o in r.get("recv") or []:
                if m := _PARAM.match(o):
                    out[(m.group(1), int(m.group(2)))] = of[s]
    return out


# ---- Python source in C++ strings ---------------------------------------------------------------

CODE_CALLEE = re.compile(
    r"@F@(_doCommand|_runCommand|doCommandT|runString|runStringArg|runStringObject"
    r"|cmdAppObjectArgs|cmdAppObject|cmdGuiObject|cmdAppDocument|cmdAppDocumentArgs"
    r"|cmdGuiDocument)[#<]"
)
# what the templated helpers put before the string they are given
_PREFIX = {
    "cmdAppObject": "App.getDocument('d').getObject('o').",
    "cmdAppObjectArgs": "App.getDocument('d').getObject('o').",
    "cmdGuiObject": "Gui.getDocument('d').getObject('o').",
    "cmdAppDocument": "App.getDocument('d').",
    "cmdAppDocumentArgs": "App.getDocument('d').",
    "cmdGuiDocument": "Gui.getDocument('d').",
}
_FORMAT = re.compile(r"%(?:\d+\$)?[-+ 0#]*[\d.*]*(?:hh|h|ll|l|z)?[sdifgGeEuxXc]")
_ALIAS = {"App": "FreeCAD", "Gui": "FreeCADGui"}
# the types behind the first steps of a command; the binding tables give names, not types
RETURNS = {
    "FreeCAD.getDocument": "App.Document",
    "FreeCAD.activeDocument": "App.Document",
    "FreeCAD.ActiveDocument": "App.Document",
    "FreeCAD.newDocument": "App.Document",
    "FreeCAD.openDocument": "App.Document",
    "App.Document.getObject": "App.DocumentObject",
    "App.Document.addObject": "App.DocumentObject",
    "App.Document.ActiveObject": "App.DocumentObject",
    "FreeCADGui.getDocument": "Gui.Document",
    "FreeCADGui.activeDocument": "Gui.Document",
    "FreeCADGui.ActiveDocument": "Gui.Document",
}


def parse_code(text: str) -> ast.Module | None:
    """A printf-style command as Python: each conversion becomes a placeholder name."""
    src = _FORMAT.sub("CG_ARG", text).replace("%%", "%").strip()
    try:
        return ast.parse(src)
    except (SyntaxError, ValueError):
        return None


def _accesses(tree: ast.Module):
    """(node, role) of every attribute and called name: calls | writes | reads."""
    called = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute):
            if id(n) in called:
                yield n, "calls"
            else:
                yield n, "writes" if isinstance(n.ctx, ast.Store) else "reads"


def _type_of(node: ast.AST) -> str | None:
    """The module or type a receiver is known to be, by RETURNS; None if unknown."""
    if isinstance(node, ast.Name):
        return _ALIAS.get(node.id, node.id if node.id[:1].isupper() else None)
    if isinstance(node, ast.Call):
        node = node.func
    if isinstance(node, ast.Attribute):
        owner = _type_of(node.value)
        return RETURNS.get(f"{owner}.{node.attr}") if owner else None
    return None


def code_strings(lift: Lift, callargs: list[dict]) -> None:
    attrs = _attribute_index(lift)
    by_name: dict[str, list[str]] = defaultdict(list)
    for uid, ep in lift.endpoints.items():
        if ep.scheme == "py" and ep.kind in ("method", "function"):
            by_name[ep.key.rsplit(".", 1)[-1]].append(uid)
    uses = _Uses("code-string")
    for c in callargs:
        m = CODE_CALLEE.search(c["callee"])
        if m is None:
            continue
        helper = m.group(1)
        args = c["args"][2:] if helper in ("_doCommand", "_runCommand") else c["args"]
        literals = [a["s"] for a in args if a and "s" in a]
        if helper in _PREFIX:  # the command is the argument after the object
            literals = [a["s"] for a in args[1:2] if a and "s" in a]
        if not literals:
            lift.notes["code_strings_built_at_run_time"] += 1
            continue
        tree = parse_code(_PREFIX.get(helper, "") + literals[0])
        if tree is None:
            lift.notes["code_strings_unparsable"] += 1
            continue
        lift.notes["code_strings_parsed"] += 1
        site = [c["site"]]
        for node, role in _accesses(tree):
            name = node.attr
            owner = _type_of(node.value)
            exact = f"ep:py:{owner}.{name}" if owner else None
            if exact in lift.endpoints:
                uses.add("Symbol", c["src"], exact, role, site, "exact")
                continue
            if name in BUILTIN_METHODS or name == "CG_ARG":
                continue
            hits = (by_name if role == "calls" else attrs).get(name, [])
            if 0 < len(hits) <= MAX_NAME_CANDIDATES:
                for uid in hits:
                    uses.add("Symbol", c["src"], uid, role, site, "pattern", len(hits))
            elif hits:
                lift.notes["code_string_names_too_many_candidates"] += 1
            elif not (owner and role == "reads"):
                lift.notes["code_string_names_unknown"] += 1
    uses.write(lift)
