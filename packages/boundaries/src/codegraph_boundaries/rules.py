"""Pure rules: fact records -> endpoints and links. No I/O, so every rule is unit-tested.

Inputs are the records the extractors write (schema 0.5): C++ ``init`` and ``callarg`` records,
``calls`` edges and ``sym`` records from ``tus/*.jsonl``; Python ``pycall``, ``pymod``,
``pyclass`` and ``pyfunc`` records from ``python.jsonl``; plus the text of binding stubs.

Mechanisms covered (docs/boundaries.md section 1):
- CPython tables: ``PyTypeObject`` (``tp_name`` + ``tp_methods`` / ``tp_getset`` / ``tp_members``)
  and ``PyModuleDef`` (``m_name`` + ``m_methods``), linked to their ``PyMethodDef`` /
  ``PyGetSetDef`` / ``PyMemberDef`` tables by the variable references in the initialiser;
- FreeCAD module stubs: ``<X>ModulePy::Methods`` generated from ``<dotted.name>.module.pyi``;
- PyCXX modules: ``Py::ExtensionModule<M>("name")`` + ``add_{varargs,keyword,noargs}_method``;
- FreeCAD's generated ``staticCallback_<m>`` wrappers, followed to the hand-written method;
- Python uses: calls whose import target names an endpoint (exact), and calls by attribute
  name that match the methods of few enough endpoints (pattern).
"""

from __future__ import annotations

import ast
from collections import defaultdict
from dataclasses import dataclass, field

DERIVED_BY = "cg-lift-boundaries"
# exact: the key is written in the code; typed: the receiver's type is inferred; pattern: by name
TRUST_RANK = {"exact": 0, "typed": 1, "pattern": 2}
MAX_NAME_CANDIDATES = 3  # a by-name call links to at most this many same-named endpoints
PYCXX_ADD = ("@F@add_varargs_method", "@F@add_keyword_method", "@F@add_noargs_method")


@dataclass
class Endpoint:
    scheme: str
    key: str
    kind: str
    boundary: str

    @property
    def uid(self) -> str:
        return f"ep:{self.scheme}:{self.key}"


@dataclass
class Link:
    rel: str  # DECLARES | IMPLEMENTS | USES | GENERATES
    src_label: str  # Symbol | File | PyFunc | PyClass | PyModule
    src: str  # the source node's key within its project (usr, path, Python id)
    dst: str  # an endpoint uid, or a File path for GENERATES
    props: dict = field(default_factory=dict)


@dataclass
class Lift:
    endpoints: dict[str, Endpoint] = field(default_factory=dict)
    links: list[Link] = field(default_factory=list)
    notes: dict[str, int] = field(default_factory=lambda: defaultdict(int))

    def endpoint(self, scheme: str, key: str, kind: str, boundary: str) -> Endpoint:
        ep = Endpoint(scheme, key, kind, boundary)
        return self.endpoints.setdefault(ep.uid, ep)

    def link(self, rel: str, src_label: str, src: str, dst: str, **props) -> None:
        props.setdefault("derived_by", DERIVED_BY)
        self.links.append(Link(rel, src_label, src, dst, props))


# ---- C++ side -------------------------------------------------------------------------------


def _vals(row: list, key: str) -> list[dict]:
    return [v for v in row if v and key in v]


def _first(row: list, key: str) -> dict | None:
    hits = _vals(row, key)
    return hits[0] if hits else None


def _table_kind(init: dict) -> str | None:
    t = init["type"]
    for kind in ("PyMethodDef", "PyGetSetDef", "PyMemberDef"):
        if t.startswith(kind) or t.startswith(f"struct {kind}"):
            return kind
    return None


def _add_table(lift: Lift, owner: str, init: dict, boundary: str, mechanism: str) -> None:
    """The rows of one method / getset / member table, as endpoints ``<owner>.<name>``."""
    kind = _table_kind(init)
    where = f"{init['file']}:{init['line']}"
    for row in init["rows"]:
        name = _first(row, "s")
        if not name or not name["s"]:
            continue
        ep_kind = "method" if kind == "PyMethodDef" else "attribute"
        ep = lift.endpoint("py", f"{owner}.{name['s']}", ep_kind, boundary)
        lift.link(
            "DECLARES",
            "File",
            init["file"],
            ep.uid,
            mechanism=mechanism,
            evidence=[where],
            trust="exact",
        )
        if kind == "PyMemberDef":
            fld = _first(row, "field")
            if fld and fld["field"]:
                lift.link(
                    "IMPLEMENTS",
                    "Symbol",
                    fld["field"],
                    ep.uid,
                    mechanism=mechanism,
                    evidence=[where],
                    trust="exact",
                    role="field",
                    path=fld["path"],
                )
            continue
        roles = ["call"] if kind == "PyMethodDef" else ["get", "set"]
        for role, fn in zip(roles, _vals(row, "fn"), strict=False):
            lift.link(
                "IMPLEMENTS",
                "Symbol",
                fn["fn"],
                ep.uid,
                mechanism=mechanism,
                evidence=[where],
                trust="exact",
                role=role,
            )


def public_type_names(lift: Lift, inits: list[dict], callargs: list[dict]) -> list[dict]:
    """``inits`` with each type's ``tp_name`` as Python code knows it.

    FreeCAD's generator falls back to the twin's name, so Part's Edge, Solid, Vertex and others
    all say ``Part.TopoShape``; the name they are reached by is the one given to
    ``addType(&TopoShapeEdgePy::Type, module, "Edge")``: ``Part.Edge``."""
    public: dict[str, list[str]] = defaultdict(list)
    for c in callargs:
        if "@F@addType#" in c["callee"]:
            var, s = _first(c["args"], "var"), _first(c["args"], "s")
            if var and s:
                public[var["var"]].append(s["s"])
    out = []
    for i in inits:
        names = public.get(i["var"]) if i["type"].endswith("PyTypeObject") else None
        tp = (
            next((v for v in i["rows"][0] if v and v.get("at") == "tp_name"), None)
            if names
            else None
        )
        if tp and "." in tp["s"] and tp["s"].rsplit(".", 1)[-1] not in names:
            renamed = tp | {"s": f"{tp['s'].rsplit('.', 1)[0]}.{names[0]}"}
            i = i | {"rows": [[renamed if v is tp else v for v in i["rows"][0]], *i["rows"][1:]]}
            lift.notes["types_renamed"] += 1
        out.append(i)
    return out


def cpython_tables(lift: Lift, inits: list[dict], boundary: str) -> None:
    """PyTypeObject and PyModuleDef initialisers, with the tables their variables name."""
    by_var = {i["var"]: i for i in inits}
    for init in inits:
        t = init["type"]
        if not (t.endswith("PyTypeObject") or t.endswith("PyModuleDef")):
            continue
        row = init["rows"][0] if init["rows"] else []
        named = [v for v in _vals(row, "s") if v.get("at") in (None, "tp_name", "m_name")]
        if not named or not named[0]["s"]:
            continue
        owner = named[0]["s"]
        kind = "type" if t.endswith("PyTypeObject") else "module"
        ep = lift.endpoint("py", owner, kind, boundary)
        lift.link(
            "DECLARES",
            "File",
            init["file"],
            ep.uid,
            mechanism="binding-table",
            evidence=[f"{init['file']}:{init['line']}"],
            trust="exact",
        )
        for v in _vals(row, "var"):
            table = by_var.get(v["var"])
            if table and _table_kind(table):
                _add_table(lift, owner, table, boundary, "binding-table")
                lift.notes[f"{kind}_tables"] += 1


def freecad_module_stubs(
    lift: Lift, inits: list[dict], stub_paths: list[str], boundary: str
) -> None:
    """``<ns>::<X>ModulePy::Methods`` in ``build/<b>/<dir>/<X>ModulePy.cpp`` is generated from
    ``<dir>/<dotted.name>.module.pyi`` whose last name component is X; the module is
    ``dotted.name`` (``src/App/FreeCAD.module.pyi`` -> ``FreeCAD``)."""
    stubs: dict[tuple[str, str], str] = {}
    for p in stub_paths:
        d, name = p.rsplit("/", 1)
        dotted = name.removesuffix(".module.pyi")
        stubs[(d, dotted.rsplit(".", 1)[-1])] = dotted
    for init in inits:
        var = init["var"]
        if not var.endswith("ModulePy@Methods") or _table_kind(init) != "PyMethodDef":
            continue
        cls = var.rsplit("@", 2)[-2]  # ...@S@FreeCADModulePy@Methods -> FreeCADModulePy
        short = cls.removesuffix("ModulePy")
        gen_dir = init["file"].rsplit("/", 1)[0]
        src_dir = "src/" + gen_dir.split("/src/", 1)[1] if "/src/" in gen_dir else gen_dir
        module = stubs.get((src_dir, short))
        if module is None:
            lift.notes["module_stub_missing"] += 1
            continue
        ep = lift.endpoint("py", module, "module", boundary)
        stub = f"{src_dir}/{module}.module.pyi"
        lift.link("DECLARES", "File", stub, ep.uid, mechanism="binding-table", trust="exact")
        lift.link("GENERATES", "File", stub, init["file"], tool="FreeCAD bindings generator")
        _add_table(lift, module, init, boundary, "binding-table")


def pycxx_modules(lift: Lift, callargs: list[dict], boundary: str) -> None:
    """``Py::ExtensionModule<M>("name")`` in M's constructor, then ``add_*_method("f", &M::f)``."""
    names: dict[str, str] = {}
    for c in callargs:
        if "@ExtensionModule" in c["callee"] and "@F@ExtensionModule#" in c["callee"]:
            s = _first(c["args"], "s")
            if s and s["s"]:
                names[c["src"]] = s["s"]
    for c in callargs:
        if c["src"] not in names or not any(f"{a}#" in c["callee"] for a in PYCXX_ADD):
            continue
        s, fn = _first(c["args"], "s"), _first(c["args"], "fn")
        if not s or not fn:
            continue
        module = names[c["src"]]
        lift.endpoint("py", module, "module", boundary)
        ep = lift.endpoint("py", f"{module}.{s['s']}", "function", boundary)
        site = c["site"].rsplit(":", 1)[0]
        lift.link(
            "DECLARES",
            "Symbol",
            c["src"],
            ep.uid,
            mechanism="binding-table",
            evidence=[site],
            trust="exact",
        )
        lift.link(
            "IMPLEMENTS",
            "Symbol",
            fn["fn"],
            ep.uid,
            mechanism="binding-table",
            evidence=[site],
            trust="exact",
            role="call",
        )
        lift.notes["pycxx_functions"] += 1


def static_callbacks(lift: Lift, calls: list[dict]) -> None:
    """FreeCAD's generated ``staticCallback_<m>`` calls the hand-written ``<Class>::<m>``: link
    that method too, and mark the generated wrapper."""
    by_src: dict[str, list[dict]] = defaultdict(list)
    for e in calls:
        if "@F@staticCallback_" in e["src"]:
            by_src[e["src"]].append(e)
    extra = []
    for link in lift.links:
        if link.rel != "IMPLEMENTS" or "@F@staticCallback_" not in link.src:
            continue
        member = link.src.split("@F@staticCallback_", 1)[1].split("#", 1)[0]
        cls = link.src.split("@F@staticCallback_", 1)[0]
        for e in by_src.get(link.src, []):
            if e["dst"].startswith(f"{cls}@F@{member}#"):
                link.props["wrapper"] = True
                extra.append(
                    Link(
                        "IMPLEMENTS",
                        "Symbol",
                        e["dst"],
                        link.dst,
                        link.props | {"wrapper": False, "evidence": e.get("sites", [])[:3]},
                    )
                )
                break
    lift.links += extra
    lift.notes["implementations_behind_wrappers"] = len(extra)


# ---- stubs (declarations with lines) ----------------------------------------------------------


def stub_declarations(lift: Lift, stub_texts: dict[str, str], generated_files: set[str]) -> None:
    """A class stub ``<dir>/<Name>.pyi`` declares the members of the type generated into
    ``build/<b>/<dir>/<Name>Py.cpp``; link each member endpoint to its line in the stub, and the
    stub to the generated file (GENERATES)."""
    gen_by_src: dict[str, str] = {}
    for g in generated_files:
        if "/src/" in g and g.endswith("Py.cpp"):
            gen_by_src["src/" + g.split("/src/", 1)[1].removesuffix("Py.cpp") + ".pyi"] = g
    owners: dict[str, str] = {}  # generated file -> the type endpoint it declares
    for link in lift.links:
        if (
            link.rel == "DECLARES"
            and link.src_label == "File"
            and lift.endpoints[link.dst].kind == "type"
        ):
            owners[link.src] = lift.endpoints[link.dst].key
    for stub, text in stub_texts.items():
        gen = gen_by_src.get(stub)
        owner = owners.get(gen) if gen else None
        if owner is None:
            continue
        lift.link("GENERATES", "File", stub, gen, tool="FreeCAD bindings generator")
        try:
            tree = ast.parse(text)
        except SyntaxError:
            lift.notes["stub_unparsable"] += 1
            continue
        for cls in (n for n in tree.body if isinstance(n, ast.ClassDef)):
            for n in cls.body:
                name = None
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    name = n.name
                elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
                    name = n.target.id
                uid = f"ep:py:{owner}.{name}" if name else None
                if uid in lift.endpoints:
                    lift.link(
                        "DECLARES",
                        "File",
                        stub,
                        uid,
                        mechanism="binding-table",
                        evidence=[f"{stub}:{n.lineno}"],
                        trust="exact",
                    )
                    lift.notes["stub_members"] += 1
            lift.link(
                "DECLARES",
                "File",
                stub,
                f"ep:py:{owner}",
                mechanism="binding-table",
                evidence=[f"{stub}:{cls.lineno}"],
                trust="exact",
            )
            break  # one exported class per stub


# ---- Python side ------------------------------------------------------------------------------


# Method names of Python's own types and files, and of the libraries every screen uses (Qt
# signals and widgets, logging): `d.get(k)`, `sig.connect(f)`, `log.debug(s)` say nothing about
# which extension type the receiver is, so a by-name call with one of these names is not linked.
BUILTIN_METHODS = frozenset(
    name for t in (dict, list, str, bytes, set, tuple, object, int, float) for name in dir(t)
) | {
    "read",
    "write",
    "close",
    "flush",
    "seek",
    "readline",
    "readlines",
    "start",
    "join",
    "run",
    "connect",
    "disconnect",
    "emit",
    "show",
    "hide",
    "update",
    "debug",
    "info",
    "warning",
    "error",
    "critical",
    "exception",
}


def python_uses(
    lift: Lift,
    pycalls: list[dict],
    labels: dict[str, str],
    files: dict[str, str],
    py_methods: dict[str, list[str]] | None = None,
    types=None,
) -> None:
    """Calls that did not resolve inside the project, joined to the endpoints:
    an import target equal to an endpoint key is ``exact``; a call by attribute name links to
    every method endpoint of that name when there are at most MAX_NAME_CANDIDATES (``pattern``,
    with ``candidates``). ``py_candidates`` counts the project's own Python methods of that
    name (``py_methods``), which the receiver may be instead: filter on it for precision.
    Names in BUILTIN_METHODS are never linked by name. With ``types`` (types.TypeModel), a call
    whose receiver is known links to that type's member only (``typed``), to members of types
    derived from it (``pattern``, fewer candidates), or to nothing."""
    py_methods = py_methods or {}
    py_also: dict[str, int] = {}
    keys = {ep.key: uid for uid, ep in lift.endpoints.items() if ep.scheme == "py"}
    by_name: dict[str, list[str]] = defaultdict(list)
    for uid, ep in lift.endpoints.items():
        if ep.scheme == "py" and ep.kind in ("method", "attribute", "function"):
            by_name[ep.key.rsplit(".", 1)[-1]].append(uid)
    agg: dict[tuple[str, str], dict] = {}

    def add(src: str, uid: str, site: str, trust: str, candidates: int) -> None:
        a = agg.setdefault(
            (src, uid), {"n": 0, "sites": [], "trust": trust, "candidates": candidates}
        )
        if TRUST_RANK[trust] < TRUST_RANK[a["trust"]]:
            a["trust"], a["candidates"] = trust, candidates
        a["n"] += 1
        if len(a["sites"]) < 20:
            a["sites"].append(site)

    for c in pycalls:
        src = c["src"]
        if src not in labels:
            continue
        site = f"{files.get(src, '?')}:{c['line']}:{c['col'] + 1}"
        if c["tier"] == "import" and c.get("target") in keys:
            add(src, keys[c["target"]], site, "exact", 1)
            lift.notes["uses_exact_calls"] += 1
            continue
        known = types.member(c.get("recv"), c["name"]) if types else None
        if known:
            kind, uids = known
            lift.notes[f"uses_{kind}_calls"] += 1
            if kind == "typed":
                for uid in uids:
                    add(src, uid, site, "typed", 1)
                continue
            if kind == "none":
                continue
            uids = [u for u in uids if lift.endpoints[u].scheme == "py"]
            if c["name"] not in BUILTIN_METHODS and 0 < len(uids) <= MAX_NAME_CANDIDATES:
                for uid in uids:
                    add(src, uid, site, "pattern", len(uids))
                py_also[c["name"]] = len(py_methods.get(c["name"], []))
            continue
        if c["tier"] == "name":
            hits = by_name.get(c["name"], [])
            if hits and c["name"] in BUILTIN_METHODS:
                lift.notes["uses_name_builtin"] += 1
            elif 0 < len(hits) <= MAX_NAME_CANDIDATES:
                for uid in hits:
                    add(src, uid, site, "pattern", len(hits))
                py_also[c["name"]] = len(py_methods.get(c["name"], []))
                lift.notes["uses_pattern_calls"] += 1
            elif hits:
                lift.notes["uses_name_too_many_candidates"] += 1
    for (src, uid), a in agg.items():
        lift.link(
            "USES",
            labels[src],
            src,
            uid,
            role="calls",
            mechanism="binding-table",
            evidence=a["sites"],
            trust=a["trust"],
            n=a["n"],
            candidates=a["candidates"],
            py_candidates=py_also.get(lift.endpoints[uid].key.rsplit(".", 1)[-1], 0)
            if a["trust"] == "pattern"
            else 0,
        )
