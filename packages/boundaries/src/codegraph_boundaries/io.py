"""Inputs and output of the boundary lift: run directories, binding stubs, Neo4j.

The lift needs facts that ``cg-load`` does not load (``init``, ``callarg`` and unresolved
``pycall`` records), so it reads the run directories of the runs that are loaded. Stub text is
read with ``git show <rev>:<path>`` at the run's revision, so the checkout may have moved on.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tomllib
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

from codegraph_schema.projects import load_project
from codegraph_store.pynames import PyNames, passed_to
from codegraph_store.pytypes import property_ids
from neo4j import Driver

from . import cppbind, csg, freecad, rules
from .types import TypeModel

# folders that hold run folders, searched in order; $CODEGRAPH_RUNS (a:b) for a `pipeline.sh try`
RUNS_ROOTS = [
    Path(p).expanduser()
    for p in (os.environ.get("CODEGRAPH_RUNS") or "~/.cache/codegraph/runs").split(os.pathsep)
]
# callargs every lift reads: PyCXX, OpenSCAD's toString, Boost.Python and pybind11 modules
CALLARG_KEYS = (
    "ExtensionModule",
    "_method#",
    "@F@addType#",
    "@F@toString#",
    "@F@init_module_",
    "@F@pybind11_init_",
)
_CLASS_KIND = re.compile(r'"kind":"(?:CLASS_DECL|STRUCT_DECL|CLASS_TEMPLATE)"')
# a C++ class's getPyObject constructs its binding object: `new PartFeaturePy(this)`
_PY_OBJECT = re.compile(r'"src":"([^"]+)@F@getPyObject#[^"]*","dst":"([^"]+@S@(\w+Py))@F@\3#')
# What write() creates; must be active in packages/schema/linkml/code_analysis.yaml (tested).
WRITES_LABELS = {"Boundary", "Endpoint"}
WRITES_RELS = {"HAS_ENDPOINT", "DECLARES", "IMPLEMENTS", "USES", "GENERATES"}


@dataclass
class RunFacts:
    project: str
    rev: str
    inits: list[dict] = field(default_factory=list)
    callargs: list[dict] = field(default_factory=list)
    calls: list[dict] = field(default_factory=list)  # only from staticCallback_ wrappers
    pycalls: list[dict] = field(default_factory=list)  # only import / name tiers
    py_labels: dict[str, str] = field(default_factory=dict)
    py_files: dict[str, str] = field(default_factory=dict)
    rets: list[dict] = field(default_factory=list)  # only from name() functions
    py_methods: dict[str, list[str]] = field(default_factory=dict)  # name -> method ids
    fields: list[dict] = field(default_factory=list)  # C++ members of a Property type
    proxy_syms: dict[str, dict] = field(default_factory=dict)  # FeaturePythonImp methods, by usr
    pyattrs: list[dict] = field(default_factory=list)  # of objects other than self / cls
    py_bases: dict[str, list[str]] = field(default_factory=dict)  # class -> base class ids
    py_own_calls: list[dict] = field(default_factory=list)  # that may reach project functions
    py_imports: dict[str, list[tuple[str, list[str]]]] = field(default_factory=dict)
    py_static: set[str] = field(default_factory=set)  # methods without a self
    py_returns: dict[str, list[str]] = field(default_factory=dict)  # function -> origins
    py_fields: dict[tuple[str, str], list[str] | None] = field(default_factory=dict)
    py_properties: set[str] = field(default_factory=set)  # methods read without a call
    classes: dict[str, str] = field(default_factory=dict)  # C++ class usr -> qualified name
    inherits: dict[str, list[str]] = field(default_factory=dict)  # C++ class -> bases
    py_of: dict[str, str] = field(default_factory=dict)  # C++ class -> its binding class


def boundary_records() -> list[dict]:
    text = resources.files("codegraph_boundaries").joinpath("boundaries.toml").read_text()
    return tomllib.loads(text)["boundary"]


def _run_info(run: Path) -> tuple[str, str]:
    for name in ("runs.jsonl", "python.jsonl", "git.jsonl"):
        p = run / name
        if p.exists():
            with p.open() as fh:
                r = json.loads(fh.readline())
            return r.get("project", "freecad"), r.get("rev") or r.get("freecad_rev", "")
    raise FileNotFoundError(f"{run}: no run record")


def run_project(run: Path) -> str:
    return _run_info(run)[0]


def read_run(run: Path) -> RunFacts:
    project, rev = _run_info(run)
    f = RunFacts(project, rev)
    keep = {  # callargs kept from these files whatever they call
        f'"site":"{path}:'
        for b in boundary_records()
        if project in b["projects"]
        for path in (b.get(project, {}).get("callbacks") or {})
    }
    syms: dict[str, dict] = {}
    for p in sorted((run / "tus").glob("*.jsonl")):
        with p.open(encoding="utf-8") as fh:
            for line in fh:
                if '"t":"init"' in line:
                    f.inits.append(json.loads(line))
                elif '"t":"sym"' in line:
                    if '"kind":"FIELD_DECL"' in line and "Property" in line:
                        r = json.loads(line)
                        if "Property" in (r.get("type") or ""):
                            syms[r["usr"]] = r
                    elif _CLASS_KIND.search(line):
                        r = json.loads(line)
                        f.classes[r["usr"]] = r["qname"]
                    elif "FeaturePythonImp@F@" in line and '"def":true' in line:
                        r = json.loads(line)
                        f.proxy_syms[r["usr"]] = r
                elif '"k":"inherits"' in line:
                    r = json.loads(line)
                    if r["dst"] not in f.inherits.setdefault(r["src"], []):
                        f.inherits[r["src"]].append(r["dst"])
                elif '"k":"calls"' in line and (m := _PY_OBJECT.search(line)):
                    f.py_of.setdefault(m.group(1), m.group(2))
                elif '"t":"callarg"' in line and (
                    any(k in line for k in CALLARG_KEYS)
                    or any(f in line for f in keep)
                    or freecad.CODE_CALLEE.search(line)
                ):
                    f.callargs.append(json.loads(line))
                elif '"t":"ret"' in line and "@F@name#" in line:
                    f.rets.append(json.loads(line))
                elif '"k":"calls"' in line and "@F@staticCallback_" in line:
                    f.calls.append(json.loads(line))
    f.fields = list(syms.values())
    seen = set()
    f.inits = [i for i in f.inits if not (i["var"] in seen or seen.add(i["var"]))]
    for name in ("callargs", "calls", "rets"):  # a header's records repeat in every TU
        rows = {json.dumps(r, sort_keys=True): r for r in getattr(f, name)}
        setattr(f, name, list(rows.values()))
    py = run / "python.jsonl"
    if py.exists():
        labels = {"pymod": "PyModule", "pyclass": "PyClass", "pyfunc": "PyFunc"}
        with py.open(encoding="utf-8") as fh:
            for line in fh:
                r = json.loads(line)
                t = r["t"]
                if t in labels:
                    f.py_labels[r["id"]] = labels[t]
                    f.py_files[r["id"]] = r["file"]
                    if t == "pyfunc" and r.get("method"):
                        f.py_methods.setdefault(r["name"], []).append(r["id"])
                        f.py_properties |= property_ids({r["id"]: r})
                        if "staticmethod" in r.get("decorators", ()):
                            f.py_static.add(r["id"])
                    elif t == "pyclass":
                        f.py_bases[r["id"]] = r.get("base_ids") or []
                elif t == "edge" and r["k"] == "imports" and r.get("names"):
                    f.py_imports.setdefault(r["src"], []).append((r["dst"], r["names"]))
                elif t == "pyret":
                    f.py_returns[r["src"]] = r["recv"]
                elif t == "pyfield":
                    f.py_fields[(r["cls"], r["name"])] = r["recv"]
                elif t == "pyattr":
                    if r["base"] not in ("self", "cls", "class"):
                        f.pyattrs.append(r)
                elif t == "pycall":
                    if r["tier"] in ("import", "name"):
                        f.pycalls.append(r)
                    if r["tier"] != "name":
                        f.py_own_calls.append(r)
    return f


def texts_at(project: str, rev: str, root: Path | None = None) -> dict[str, str]:
    """The source text the lift needs (``wanted_files``), as it was at ``rev``."""
    pyi, paths = wanted_files(project)
    if not pyi and not paths:
        return {}
    root = root or load_project(project).root
    sha = rev.rsplit("-g", 1)[-1]

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(root), *args], capture_output=True, text=True, check=True
        ).stdout

    tracked = git("ls-tree", "-r", "--name-only", sha).split()
    out = {}
    for p in tracked:
        if (pyi and p.endswith(".pyi")) or p in paths:
            out[p] = git("show", f"{sha}:{p}")
    return out


def _lift_freecad_python_cpp(lift: rules.Lift, f: RunFacts, texts: dict, b: dict) -> None:
    bid = b["id"]
    pyi = {p: t for p, t in texts.items() if p.endswith(".pyi")}
    inits = rules.public_type_names(lift, f.inits, f.callargs)
    rules.cpython_tables(lift, inits, bid)
    module_stubs = [p for p in pyi if p.endswith(".module.pyi")]
    rules.freecad_module_stubs(lift, f.inits, module_stubs, bid)
    rules.pycxx_modules(lift, f.callargs, bid)
    rules.static_callbacks(lift, f.calls)
    generated = {i["file"] for i in f.inits if i["file"].startswith("build/")}
    class_stubs = {p: t for p, t in pyi.items() if not p.endswith(".module.pyi")}
    rules.stub_declarations(lift, class_stubs, generated)
    freecad.property_endpoints(lift, f.fields, bid)
    proxies = b.get(f.project, {}).get("proxies") or {}
    proxy_syms = {
        f"{prefix}.{s['name']}": s
        for prefix in proxies
        for s in f.proxy_syms.values()
        if s["qname"].replace("::", ".").startswith(f"{prefix}Imp.")
    }
    kinds = freecad.proxy_callbacks(
        lift,
        {prefix: texts[path] for prefix, path in proxies.items() if path in texts},
        proxy_syms,
        freecad.proxy_classes(f.pyattrs, f.py_bases),
        f.py_methods,
        bid,
    )
    names = PyNames(f.py_labels, f.py_imports)
    types = TypeModel(
        lift,
        pyi,
        inits,
        f.classes,
        f.inherits,
        f.py_of,
        f.fields,
        freecad.proxy_params(kinds, f.pyattrs, f.py_methods),
        f.py_returns,
        passed_to(f.py_own_calls, f.pycalls, names, f.py_bases, f.py_static),
        names,
        f.py_bases,
        f.py_fields,
        f.py_properties,
    )
    rules.python_uses(lift, f.pycalls, f.py_labels, f.py_files, f.py_methods, types)
    freecad.attribute_uses(lift, f.pyattrs, f.py_labels, f.py_files, types)
    freecad.code_strings(lift, f.callargs)


def _lift_freecad_openscad(lift: rules.Lift, f: RunFacts, texts: dict, b: dict) -> None:
    bid = b["id"]
    if f.project == "openscad":
        csg.openscad_writers(lift, f.rets, f.callargs, bid)
        return
    files = b.get(f.project, {})
    modules = {path: mid for mid, path in f.py_files.items() if f.py_labels.get(mid) == "PyModule"}
    reserved = (
        csg.reserved_tokens(texts[files["tokens"]]) if files.get("tokens") in texts else set()
    )
    nodes: set[str] = set()
    for path in files.get("grammar", []):
        if path in texts and path in modules:
            nodes |= csg.ply_grammar(lift, path, modules[path], texts[path], reserved, bid)
        else:
            lift.notes["csg_file_missing"] += 1
    for path in files.get("writers", []):
        if path in texts and path in modules:
            csg.csg_emitters(lift, path, modules[path], texts[path], nodes, bid)
        else:
            lift.notes["csg_file_missing"] += 1


def _lift_linuxcnc_python_c(lift: rules.Lift, f: RunFacts, texts: dict, b: dict) -> None:
    bid = b["id"]
    rules.cpython_tables(lift, f.inits, bid)
    cppbind.boost_python_modules(lift, f.callargs, bid)
    cppbind.pybind11_modules(lift, f.callargs, bid)
    cppbind.python_callbacks(
        lift, f.callargs, b.get(f.project, {}).get("callbacks") or {}, f.py_methods, bid
    )
    rules.python_uses(lift, f.pycalls, f.py_labels, f.py_files, f.py_methods)


LIFTS = {
    "linuxcnc-python-c": _lift_linuxcnc_python_c,
    "freecad-python-cpp": _lift_freecad_python_cpp,
    "freecad-openscad": _lift_freecad_openscad,
}


def wanted_files(project: str) -> tuple[bool, set[str]]:
    """What source text the lift needs at a run's revision: (all *.pyi, these paths)."""
    pyi, paths = False, set()
    for b in boundary_records():
        if project not in b["projects"]:
            continue
        pyi |= b["id"] == "freecad-python-cpp"
        files = b.get(project, {})
        paths |= {p for k in ("tokens", "grammar", "writers") for p in _list(files.get(k))}
        paths |= set((files.get("proxies") or {}).values())
    return pyi, paths


def _list(v) -> list[str]:
    return [] if v is None else [v] if isinstance(v, str) else list(v)


def build(facts: list[RunFacts], texts: dict[str, dict[str, str]]) -> dict[str, rules.Lift]:
    """One Lift per project, over every boundary in boundaries.toml that lists the project."""
    lifts = {}
    for f in facts:
        bs = [b for b in boundary_records() if f.project in b["projects"]]
        if not bs:
            continue
        lift = rules.Lift()
        for b in bs:
            LIFTS[b["id"]](lift, f, texts.get(f.project, {}), b)
        lifts[f.project] = lift
    return lifts


def loaded_runs(driver: Driver, db: str, roots: list[Path] = RUNS_ROOTS) -> list[Path]:
    recs = driver.execute_query("MATCH (r:Run) RETURN r.id AS id", database_=db).records
    found = (next((d / r["id"] for d in roots if (d / r["id"]).is_dir()), None) for r in recs)
    return [f for f in found if f]


def write(driver: Driver, db: str, lifts: dict[str, rules.Lift]) -> dict[str, int]:
    """Replace every Boundary, Endpoint and lift-made GENERATES edge, in one transaction."""
    counts: dict[str, int] = {}
    records = {b["id"]: b for b in boundary_records()}
    with driver.session(database=db) as s:
        s.run(
            "CREATE CONSTRAINT endpoint_uid IF NOT EXISTS FOR (e:Endpoint) REQUIRE e.uid IS UNIQUE"
        )
        s.run("CREATE CONSTRAINT boundary_id IF NOT EXISTS FOR (b:Boundary) REQUIRE b.id IS UNIQUE")
        with s.begin_transaction() as tx:

            def run(q: str, **kw) -> int:
                c = tx.run(q, **kw).consume().counters
                return (
                    c.nodes_created
                    + c.relationships_created
                    + c.nodes_deleted
                    + c.relationships_deleted
                )

            counts["deleted"] = run("MATCH (n) WHERE n:Endpoint OR n:Boundary DETACH DELETE n")
            counts["deleted"] += run(
                "MATCH ()-[g:GENERATES {derived_by: $d}]->() DELETE g", d=rules.DERIVED_BY
            )
            for project, lift in lifts.items():
                used = {ep.boundary for ep in lift.endpoints.values()}
                for bid in used:
                    b = records[bid]
                    run(
                        "MERGE (b:Boundary {id: $id}) SET b.title = $title, "
                        "b.mechanisms = $mechanisms, b.description = $description",
                        id=bid,
                        title=b["title"],
                        mechanisms=b["mechanisms"],
                        description=b["description"],
                    )
                eps = [
                    {
                        "uid": e.uid,
                        "scheme": e.scheme,
                        "key": e.key,
                        "endpoint_kind": e.kind,
                        "b": e.boundary,
                    }
                    for e in lift.endpoints.values()
                ]
                counts["Endpoint"] = (
                    counts.get("Endpoint", 0)
                    + run(
                        "UNWIND $rows AS r MATCH (b:Boundary {id: r.b}) "
                        "MERGE (e:Endpoint {uid: r.uid}) SET e.scheme = r.scheme, e.key = r.key, "
                        "e.endpoint_kind = r.endpoint_kind, e.pattern = false "
                        "MERGE (b)-[:HAS_ENDPOINT]->(e)",
                        rows=eps,
                    )
                    // 2
                )  # MERGE: an endpoint may be named by two projects (boundary B, C)
                groups: dict[tuple[str, str], list[dict]] = {}
                for link in lift.links:
                    groups.setdefault((link.rel, link.src_label), []).append(
                        {"a": f"{project}:{link.src}", "b": link.dst, "props": link.props}
                    )
                for (rel, label), rows in sorted(groups.items()):
                    if rel == "GENERATES":
                        rows = [r | {"b": f"{project}:{r['b']}"} for r in rows]
                        dst = "(b:File {uid: r.b})"
                    else:
                        dst = "(b:Endpoint {uid: r.b})"
                    n = run(
                        f"UNWIND $rows AS r MATCH (a:{label} {{uid: r.a}}) MATCH {dst} "
                        f"CREATE (a)-[x:{rel}]->(b) SET x = r.props",
                        rows=rows,
                    )
                    counts[f"{rel} from {label}"] = counts.get(f"{rel} from {label}", 0) + n
                    missing = f"{rel} from {label} (not found)"
                    counts[missing] = counts.get(missing, 0) + len(rows) - n
                    if n < len(rows):
                        counts[f"{missing}, {project}"] = len(rows) - n
            tx.commit()
    return counts
