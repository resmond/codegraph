"""Turn a run directory's JSONL facts into deduplicated graph nodes and relationships.

Graph model (schema 0.4: every fact node also has ``project`` and ``uid`` =
``<project>:<usr | path | id | name>``, unique across projects; the keys below are unique
within one project):

  (:Module {name})                      workbench / area: Mod/Part, App, Gui, tests ...
  (:File {path, module, lang, test, generated, external, tu, errors, commits, ...})
  (:Symbol:<Kind> {usr, kind, name, qname, file, line, end, def, sig, ...})
        Kind = Function | Class | Namespace | Field | Variable | Type | Enum
  (:Symbol:External {usr, name, external: true})   call/type/base targets outside FreeCAD
  (:PyModule|PyClass|PyFunc {id, ...}), (:PyExternal {id})   imports that don't resolve
  (:Run {id, ...})

  (Module)-[:CONTAINS]->(File)          (File)-[:INCLUDES]->(File)
  (Symbol)-[:DECLARED_IN]->(File)       (Symbol)-[:CONTAINS]->(Symbol)   parent -> member
  (Symbol)-[:CALLS {n, sites}]->(Symbol)   sites: "file:line:col" of each call (schema 0.2)
  (Symbol)-[:USES_TYPE]->(Symbol)       (Symbol)-[:INHERITS {access}]->(Symbol)
  (Symbol)-[:OVERRIDES]->(Symbol)       method -> base method it directly overrides (0.2)
  (Symbol)-[:REFERENCES {n, sites}]->(Symbol)  a function or a variable's initialiser names a
                                        function without calling it (0.5)
  (:PyField {id, name, cls})            an attribute of a class's instances or of the class
        (0.7), found from self.x / cls.x in its methods and its body's own assignments; id =
        <class id>.<name>, in the most basic class of the project that sets it:
        (PyClass)-[:CONTAINS]->(PyField), (PyFunc|PyClass)-[:WRITES {n, lines, ops}]->(PyField),
        (PyFunc)-[:READS {n, lines}]->(PyField); with flow, the same from BasicBlocks
  (Symbol)-[:WRITES {n, sites, ops}]->(Symbol)  (Symbol)-[:READS {n, sites}]->(Symbol)
                                        a function's body writes or reads a field or a
                                        namespace- or class-scope variable (0.7); ops: assign,
                                        compound, incdec, init, call, part
  (File)-[:CO_CHANGED {n}]->(File)      git co-change, a < b
  (PyModule|PyClass)-[:CONTAINS]->(PyClass|PyFunc)   (PyModule)-[:DECLARED_IN]->(File)
  (PyModule)-[:IMPORTS {names, how}]->(PyModule|PyExternal)
  (PyFunc|PyClass|PyModule)-[:CALLS {n, sites, tier}]->(PyFunc|PyClass|PyModule)   calls that
        resolve inside the project; tier = local | import | self (0.5) | typed (an object of
        a project class, pytypes.py)
  (:BasicBlock {id, fn, key, kind, line, end, stmts, idom, every_path, every_exit, reachable})
        a Python function's control flow (flow.jsonl; loaded with the profile's [flow] load or
        cg-load --flow; 0.6): (PyFunc)-[:CONTAINS]->(BasicBlock),
        (BasicBlock)-[:NEXT {kind}]->(BasicBlock), and (BasicBlock)-[:INTO {lines}]->(BasicBlock)
        from the block holding a resolved call to the callee's entry block (a class: its
        __init__)

Dedup: a C++ symbol repeats once per worker that walked its header; one node per USR. Its
location is the definition if there is one (else the first declaration, by path), and
``locs`` lists every distinct file:line, set only when there is more than one. Edges dedupe
on (kind, src, dst); ``calls.n`` is the maximum over TUs (the same body walked twice reports
the same count) and ``calls.sites`` the union of positions (capped at MAX_SITES).
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from codegraph_schema.projects import DEFAULT_PROJECT, Project, load_project

from .pynames import PyNames, passed_to
from .pytypes import PyModel, property_ids

KIND_LABEL = {
    "FUNCTION_DECL": "Function",
    "FUNCTION_TEMPLATE": "Function",
    "CXX_METHOD": "Function",
    "CONSTRUCTOR": "Function",
    "DESTRUCTOR": "Function",
    "CONVERSION_FUNCTION": "Function",
    "CLASS_DECL": "Class",
    "STRUCT_DECL": "Class",
    "UNION_DECL": "Class",
    "CLASS_TEMPLATE": "Class",
    "CLASS_TEMPLATE_PARTIAL_SPECIALIZATION": "Class",
    "NAMESPACE": "Namespace",
    "FIELD_DECL": "Field",
    "VAR_DECL": "Variable",
    "TYPEDEF_DECL": "Type",
    "TYPE_ALIAS_DECL": "Type",
    "ENUM_DECL": "Enum",
}
CPP_SUFFIXES = (".cpp", ".cxx", ".cc", ".c", ".h", ".hh", ".hpp", ".hxx", ".inl")
MAX_SITES = 200
SYM_PROPS = ("kind", "name", "qname", "file", "line", "end", "def", "access", "sig", "type")


@dataclass
class Graph:
    project: Project = field(default_factory=lambda: load_project(DEFAULT_PROJECT))
    run: dict[str, Any] = field(default_factory=dict)
    files: dict[str, dict] = field(default_factory=dict)
    symbols: dict[str, dict] = field(default_factory=dict)  # usr -> props (+ "label")
    externals: dict[str, dict] = field(default_factory=dict)  # usr -> {usr, name}
    rels: dict[str, list[dict]] = field(default_factory=lambda: defaultdict(list))
    py: dict[str, dict[str, dict]] = field(
        default_factory=lambda: {
            "PyModule": {},
            "PyClass": {},
            "PyFunc": {},
            "PyExternal": {},
            "PyField": {},
        }
    )
    notes: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    blocks: dict[str, dict] = field(default_factory=dict)  # BasicBlock id -> props (0.6)
    call_sites: list[tuple[str, int, str]] = field(default_factory=list)  # (src, line, dst)
    # (src, field id, write, ops, lines): Python state access, placed in blocks by read_flow
    attr_sites: list[tuple[str, str, bool, list[str], list[int]]] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        c = {
            "File": len(self.files),
            "Module": len({f["module"] for f in self.files.values() if not f["external"]}),
            "Symbol": len(self.symbols),
            "Symbol:External": len(self.externals),
        }
        c |= {k: len(v) for k, v in self.py.items()}
        if self.blocks:
            c["BasicBlock"] = len(self.blocks)
        c |= {f"rel {k}": len(v) for k, v in sorted(self.rels.items())}
        return c


_PY_TEST_DIR = re.compile(r"(^|/)[^/]*[Tt]ests?/")


def _is_test(path: str) -> bool:
    """Test code by path. Python test packages are named in many ways in FreeCAD
    (OpenSCADTest/, CAMTests/, femtest/, drafttests/, test_*.py), so Python files also count
    when a directory ends in test/tests or the file name starts with test_ / Test."""
    if path.startswith("tests/") or "/tests/" in path or "/Test" in path:
        return True
    if path.endswith((".py", ".pyi")):
        name = path.rsplit("/", 1)[-1]
        return bool(_PY_TEST_DIR.search(path)) or name.startswith(("test_", "Test"))
    return False


def _file(g: Graph, path: str) -> dict:
    f = g.files.get(path)
    if f is None:
        external = path.startswith("/")
        f = {
            "path": path,
            "module": "external" if external else g.project.module_of(path),
            "lang": "py"
            if path.endswith((".py", ".pyi"))
            else "cpp"
            if path.endswith(CPP_SUFFIXES)
            else "other",
            "test": _is_test(path),
            "generated": not external and g.project.is_generated(path),
            "external": external,
        }
        g.files[path] = f
    return f


def _sym_rank(r: dict) -> tuple:
    """Lower is better: definitions first, then .cpp over headers, then path and line."""
    return (not r["def"], not r["file"].endswith((".cpp", ".cxx")), r["file"], r["line"])


def _usr_name(usr: str) -> str:
    """Readable fallback name for an external USR: the last named component."""
    for part in reversed(usr.split("@")):
        if part and part[0] not in "#>":
            return part.split("#")[0]
    return usr


def read_cpp(g: Graph, run: Path, flow: bool = True) -> None:
    """C++ facts from ``tus/*.jsonl``; with ``flow``, also C++ control flow (schema 0.7)."""
    bodies: dict[str, dict[tuple, tuple]] = defaultdict(dict)  # function -> place -> flow
    best: dict[str, dict] = {}
    locs: dict[str, set[str]] = defaultdict(set)
    metric: dict[str, dict] = {}
    parents: dict[str, str] = {}
    edges: dict[tuple[str, str, str], dict] = {}
    includes: set[tuple[str, str]] = set()
    for p in sorted((run / "tus").glob("*.jsonl")):
        here: dict[str, dict] = {}  # this TU's best record per symbol
        tu_flow: dict[str, tuple[dict, set]] = defaultdict(lambda: ({}, set()))
        with p.open(encoding="utf-8") as fh:
            for line in fh:
                r = json.loads(line)
                t = r["t"]
                if t == "sym":
                    usr = r["usr"]
                    locs[usr].add(f"{r['file']}:{r['line']}")
                    if usr not in best or _sym_rank(r) < _sym_rank(best[usr]):
                        best[usr] = r
                    if usr not in here or _sym_rank(r) < _sym_rank(here[usr]):
                        here[usr] = r
                    if "parent" in r:
                        parents.setdefault(usr, r["parent"])
                elif t == "edge":
                    k = r["k"]
                    if k == "includes":
                        includes.add((r["src"], r["dst"]))
                        continue
                    key = (k, r["src"], r["dst"])
                    e = edges.get(key)
                    if e is None:
                        edges[key] = r
                    elif k in ("calls", "refs", "writes", "reads"):
                        e["n"] = max(e["n"], r["n"])
                        if r.get("sites"):
                            e["sites"] = list(dict.fromkeys([*e.get("sites", []), *r["sites"]]))
                        if r.get("ops"):
                            e["ops"] = sorted({*e.get("ops", []), *r["ops"]})
                elif t == "cppblock":
                    if flow:
                        tu_flow[r["fn"]][0][r["id"]] = {
                            k: v for k, v in r.items() if k != "t" and v is not None
                        }
                elif t == "cppflow":
                    if flow:
                        fn = r["a"].rpartition("#")[0]
                        tu_flow[fn][1].add((r["a"], r["b"], r["kind"]))
                elif t == "metric":
                    m = metric.get(r["usr"])
                    if m is None or r["lines"] > m["lines"]:
                        metric[r["usr"]] = r
                elif t == "tu":
                    f = _file(g, r["file"])
                    f |= {"tu": True, "errors": r["errors"], "parse_s": r["parse_s"]}
                    g.notes["tu"] += 1
                    g.notes["tu_errors"] += r["errors"] > 0
        for fn, body in tu_flow.items():  # the first TU to see a definition gives its flow
            bodies[fn].setdefault(_place(here.get(fn)), body)

    for usr, r in best.items():
        s = {k: r[k] for k in SYM_PROPS if k in r}
        s["usr"] = usr
        s["label"] = KIND_LABEL.get(r["kind"], "Other")
        if "flags" in r:
            s["flags"] = r["flags"]
        if s["file"].startswith("tests/"):
            s["test"] = True
        if len(locs[usr]) > 1:
            s["locs"] = sorted(locs[usr])
        if usr in metric:
            s["lines"], s["cc"] = metric[usr]["lines"], metric[usr]["cc"]
        g.symbols[usr] = s
        if s["file"]:
            _file(g, s["file"])
            g.rels["DECLARED_IN"].append({"a": usr, "b": s["file"]})

    for usr, parent in parents.items():
        if parent in g.symbols:
            g.rels["CONTAINS_SYM"].append({"a": parent, "b": usr})
        else:
            g.notes["parent_not_project"] += 1

    rel_type = {
        "calls": "CALLS",
        "uses_type": "USES_TYPE",
        "inherits": "INHERITS",
        "overrides": "OVERRIDES",
        "refs": "REFERENCES",
        "writes": "WRITES",
        "reads": "READS",
    }
    for (k, src, dst), r in edges.items():
        if src not in g.symbols:
            g.notes[f"{k}_src_missing"] += 1
            continue
        if dst not in g.symbols and dst not in g.externals:
            g.externals[dst] = {"usr": dst, "name": r.get("dst_name") or _usr_name(dst)}
        row: dict[str, Any] = {"a": src, "b": dst}
        if k in ("calls", "refs", "writes", "reads"):
            row["n"] = r["n"]
            if r.get("sites"):
                row["sites"] = sorted(r["sites"])[:MAX_SITES]
            if k == "writes":
                row["ops"] = r.get("ops", [])
        elif k == "inherits":
            row["access"] = r.get("access", "")
        g.rels[rel_type[k]].append(row)

    for src, dst in includes:
        _file(g, src)
        _file(g, dst)
        g.rels["INCLUDES"].append({"a": src, "b": dst})
    if bodies:
        _cpp_flow(g, *_one_body_each(g, bodies, best))


def _place(sym: dict | None) -> tuple:
    return (sym["file"], sym["line"]) if sym else ()


def _one_body_each(g: Graph, bodies: dict[str, dict], best: dict) -> tuple[dict, set]:
    """Blocks and edges of one definition per function. Two files can define functions with the
    same USR (``main``, helpers of the same name in two .cpp files); their block ids are equal
    too, so mixing them gives a flow neither has. The symbol's own file and line decide."""
    cblocks: dict[str, dict] = {}
    cedges: set[tuple[str, str, str]] = set()
    for fn, places in bodies.items():
        if len(places) > 1:
            g.notes["cpp_flow_function_defined_twice"] += 1
        blocks, edges = places.get(_place(best.get(fn))) or places[min(places)]
        cblocks |= blocks
        cedges |= edges
    return cblocks, cedges


def _spans(g: Graph, fns) -> dict[str, list[tuple[int, int, str]]]:
    """Per function: (line, end, block id) of its code blocks, for placing lines in blocks."""
    out: dict[str, list[tuple[int, int, str]]] = defaultdict(list)
    for i, b in g.blocks.items():
        if b["fn"] in fns and b["kind"] not in ("entry", "exit"):
            out[b["fn"]].append((b["line"], b["end"], i))
    return out


def _block_at(spans: list[tuple[int, int, str]], line: int) -> str | None:
    hits = [(e - s, i) for s, e, i in spans if s <= line <= e]
    return min(hits)[1] if hits else None


def _cpp_flow(g: Graph, cblocks: dict[str, dict], cedges: set) -> None:
    """C++ blocks of the project's functions, NEXT, INTO from the block holding each call site
    to the callee's entry, and WRITES / READS by block (schema 0.7)."""
    fns = set()
    for i, b in cblocks.items():
        if b["fn"] in g.symbols:
            g.blocks[i] = b
            fns.add(b["fn"])
            g.rels["CPP_FLOW_CONTAINS"].append({"a": b["fn"], "b": i})
    g.rels["NEXT"] += [
        {"a": a, "b": b, "kind": k} for a, b, k in sorted(cedges) if a in g.blocks and b in g.blocks
    ]
    spans = _spans(g, fns)
    for key, out in (("CALLS", "INTO"), ("WRITES", "CPP_FLOW_WRITES"), ("READS", "CPP_FLOW_READS")):
        acc: dict[tuple[str, str], dict] = {}
        for r in g.rels.get(key, []):
            src = r["a"]
            if src not in spans:
                continue
            target = f"{r['b']}#entry" if key == "CALLS" else r["b"]
            if key == "CALLS" and target not in g.blocks:
                continue
            home = g.symbols[src].get("file")
            for site in r.get("sites", []):
                file, line, _col = site.rsplit(":", 2)
                if file != home:  # in a macro's header, or in another definition of the USR
                    g.notes[f"cpp_flow_{key.lower()}_in_another_file"] += 1
                    continue
                blk = _block_at(spans[src], int(line))
                if blk is None:
                    g.notes[f"cpp_flow_{key.lower()}_outside_blocks"] += 1
                    continue
                row = acc.setdefault((blk, target), {"a": blk, "b": target, "lines": []})
                row["lines"].append(int(line))
                if key == "WRITES":
                    row["ops"] = r.get("ops", [])
        g.rels[out] += list(acc.values())


def read_python(g: Graph, path: Path) -> None:
    if not path.exists():
        g.notes["python_missing"] += 1
        return
    imports, pycalls, attrs, bases = [], [], [], {}
    returns: dict[str, list[str]] = {}
    fields: dict[tuple[str, str], list[str] | None] = {}
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            r = json.loads(line)
            t = r["t"]
            if t == "pymod":
                g.py["PyModule"][r["id"]] = {k: r[k] for k in ("id", "file", "lines", "doc")}
                _file(g, r["file"])
                g.rels["PY_DECLARED_IN"].append({"a": r["id"], "b": r["file"]})
            elif t in ("pyclass", "pyfunc"):
                label = "PyClass" if t == "pyclass" else "PyFunc"
                props = {k: v for k, v in r.items() if k not in ("t", "parent", "base_ids")}
                if "base_ids" in r:
                    bases[r["id"]] = r["base_ids"]
                g.py[label][r["id"]] = props
                g.rels["PY_CONTAINS"].append({"a": r["parent"], "b": r["id"]})
            elif t == "edge" and r["k"] == "imports":
                imports.append(r)
            elif t == "pycall":
                pycalls.append(r)
            elif t == "pyattr":
                attrs.append(r)
            elif t == "pyret":
                returns[r["src"]] = r["recv"]
            elif t == "pyfield":
                fields[(r["cls"], r["name"])] = r["recv"]
            elif t == "pyerror":
                g.notes["py_parse_errors"] += 1

    mods = g.py["PyModule"]
    by_suffix: dict[str, list[str]] = defaultdict(list)
    for mid in mods:
        parts = mid.split(".")
        for i in range(len(parts)):
            by_suffix[".".join(parts[i:])].append(mid)

    seen: dict[tuple[str, str], dict] = {}
    for r in imports:
        src, dst = r["src"], r["dst"]
        if dst.startswith("."):  # relative: from .x import y / from .. import z
            level = len(dst) - len(dst.lstrip("."))
            base = src.split(".")[:-level]
            dst = ".".join([*base, dst.lstrip(".")] if dst.lstrip(".") else base)
        if dst in mods:
            target, how = dst, "exact"
        elif len(by_suffix.get(dst, [])) == 1:
            target, how = by_suffix[dst][0], "suffix"
        else:
            target, how = dst, "external"
            g.py["PyExternal"].setdefault(dst, {"id": dst})
        key = (src, target)
        if key in seen:
            seen[key]["names"] = sorted(set(seen[key]["names"]) | set(r.get("names", [])))
            continue
        seen[key] = {"a": src, "b": target, "how": how, "names": sorted(set(r.get("names", [])))}
    g.rels["IMPORTS"] = list(seen.values())

    _py_calls(g, pycalls, bases, py_model(g, imports, pycalls, bases, returns, fields))
    _py_attrs(g, attrs, bases)

    # Python nodes in test code (same rule as File.test), so "tests for a function" works.
    for label in ("PyClass", "PyFunc"):
        for node in g.py[label].values():
            if _file(g, node["file"])["test"]:
                node["test"] = True

    # Label each Python endpoint so the loader can match it by an indexed label.
    label_of = {i: label for label, nodes in g.py.items() for i in nodes}
    rows = []
    for r in g.rels["PY_CONTAINS"]:
        la, lb = label_of.get(r["a"]), label_of.get(r["b"])
        if la and lb:
            rows.append(r | {"la": la, "lb": lb})
        else:
            g.notes["py_parent_missing"] += 1
    g.rels["PY_CONTAINS"] = rows
    for r in g.rels["IMPORTS"]:
        r["la"], r["lb"] = "PyModule", label_of[r["b"]]
    for key in ("PY_CALLS", "PY_WRITES", "PY_READS", "PY_FIELD"):
        for r in g.rels[key]:
            r["la"], r["lb"] = label_of[r["a"]], label_of[r["b"]]


def _finder(g: Graph):
    """Python ids of the project, and a lookup of a dotted name: exact, else a unique suffix."""
    ids = {i for label in ("PyModule", "PyClass", "PyFunc") for i in g.py[label]}
    by_suffix: dict[str, list[str]] = defaultdict(list)
    for i in ids:
        parts = i.split(".")
        for k in range(1, len(parts)):
            by_suffix[".".join(parts[k:])].append(i)

    def find(dotted: str) -> str | None:
        if dotted in ids:
            return dotted
        hits = by_suffix.get(dotted, [])
        return hits[0] if len(hits) == 1 else None

    return ids, find


def _py_attrs(g: Graph, attrs: list[dict], bases: dict[str, list[str]]) -> None:
    """Resolve ``pyattr`` records of ``self`` / ``cls`` / class bodies to fields (schema 0.7).

    A class *sets* a name when its methods write ``self.name`` / ``cls.name`` or its body
    assigns it. A field belongs to the most basic class among the class and its project bases
    that sets it, so a subclass writing a base's field writes the same node. Names that are
    methods of the class or a base (properties, method references) are not fields. Accesses of
    other objects (``obj.Label = x``) are counted in the notes, not loaded."""
    _, find = _finder(g)
    classes, funcs = g.py["PyClass"], g.py["PyFunc"]
    sets: dict[str, set[str]] = defaultdict(set)
    for r in attrs:
        if r["write"] and r.get("cls") and r["base"] in ("self", "cls", "class"):
            sets[r["cls"]].add(r["name"])

    def lineage(cls: str) -> list[str]:  # the class, then its project bases, breadth first
        out, queue = [], [cls]
        while queue and len(out) < 20:
            c = queue.pop(0)
            if c in out or c not in classes:
                continue
            out.append(c)
            queue += [b for b in map(find, bases.get(c, [])) if b]
        return out

    owners: dict[tuple[str, str], str | None] = {}

    def owner(cls: str, name: str) -> str | None:
        key = (cls, name)
        if key not in owners:
            line = lineage(cls)
            if any(f"{c}.{name}" in funcs for c in line):
                owners[key] = None  # a method or property
            else:
                hits = [c for c in line if name in sets.get(c, ())]
                owners[key] = hits[-1] if hits else None
        return owners[key]

    edges: dict[tuple[str, str, str], dict] = {}
    for r in attrs:
        if r["base"] not in ("self", "cls", "class") or not r.get("cls"):
            g.notes[f"pyattr_other_object_{'writes' if r['write'] else 'reads'}"] += 1
            continue
        src = r["src"]
        if src not in funcs and src not in classes:
            continue
        fid_owner = owner(r["cls"], r["name"])
        if fid_owner is None:
            g.notes["pyattr_unresolved"] += 1
            continue
        fid = f"{fid_owner}.{r['name']}"
        if fid not in g.py["PyField"]:
            g.py["PyField"][fid] = {"id": fid, "name": r["name"], "cls": fid_owner}
            g.rels["PY_FIELD"].append({"a": fid_owner, "b": fid})
        key = ("PY_WRITES" if r["write"] else "PY_READS", src, fid)
        e = edges.setdefault(key, {"a": src, "b": fid, "n": 0, "lines": []})
        e["n"] += len(r["lines"])
        e["lines"] = sorted({*e["lines"], *r["lines"]})[:MAX_SITES]
        if r["write"]:
            e["ops"] = sorted({*e.get("ops", []), *r.get("ops", [])})
        g.attr_sites.append((src, fid, r["write"], r.get("ops", []), r["lines"]))
    for (key, _, _), e in edges.items():
        g.rels[key].append(e)


def py_model(g: Graph, imports, pycalls, bases, returns, fields) -> PyModel:
    """What the project's Python objects are (pytypes.py), from one run's records."""
    labels = {i: la for la in ("PyModule", "PyClass", "PyFunc") for i in g.py[la]}
    named: dict[str, list[tuple[str, list[str]]]] = defaultdict(list)
    for r in imports:
        if r.get("names"):
            named[r["src"]].append((r["dst"], r["names"]))
    names = PyNames(labels, named)
    funcs = g.py["PyFunc"]
    static = {i for i, f in funcs.items() if "staticmethod" in f.get("decorators", ())}
    own = [r for r in pycalls if r["tier"] != "name"]
    passed = passed_to(own, [r for r in pycalls if r["tier"] == "name"], names, bases, static)
    return PyModel(names, bases, returns, passed, fields, property_ids(funcs))


def _py_calls(
    g: Graph, pycalls: list[dict], bases: dict[str, list[str]], types: PyModel | None = None
) -> None:
    """Resolve ``pycall`` records to project functions, classes and modules (schema 0.5).

    ``local`` / ``import`` targets match a Python id exactly, else by a unique dotted suffix
    (FreeCAD imports workbench modules by their short name: ``importCSG`` is
    ``Mod.OpenSCAD.importCSG``). ``self`` calls look the method up in the class, then in its
    bases (``base_ids``, resolved the same way), breadth first. ``name`` calls on an object of a
    project class (``types``) are linked with tier ``typed``. Calls that resolve outside the
    project, and the other ``name`` calls, are not loaded: the boundary lift joins them to
    endpoints."""
    ids, find = _finder(g)

    def method(cls: str, name: str) -> str | None:
        queue, seen = [cls], set()
        while queue and len(seen) < 20:
            c = queue.pop(0)
            if c in seen or c not in g.py["PyClass"]:
                continue
            seen.add(c)
            if f"{c}.{name}" in g.py["PyFunc"]:
                return f"{c}.{name}"
            queue += [b for b in map(find, bases.get(c, [])) if b]
        return None

    edges: dict[tuple[str, str], dict] = {}
    for r in pycalls:
        tier = r["tier"]
        if tier == "self":
            dst = method(r["cls"], r["name"])
        elif tier in ("local", "import"):
            dst = find(r["target"])
        else:
            dst = None
        dsts = [dst] if dst else []
        g.notes[f"pycall_{tier}"] += 1
        if tier == "name" and types is not None and r.get("recv"):
            hits = types.called(r["recv"], r["name"])
            if hits is not None:
                g.notes["pycall_typed" if hits else "pycall_typed_no_such_method"] += 1
                dsts, tier = hits, "typed"
        if not dsts or r["src"] not in ids:
            g.notes[f"pycall_{tier}_unresolved"] += 1
            continue
        file = g.py["PyFunc"].get(r["src"], g.py["PyClass"].get(r["src"], {})).get("file")
        file = file or g.py["PyModule"].get(r["src"], {}).get("file", "?")
        for dst in dsts:
            e = edges.setdefault(
                (r["src"], dst), {"a": r["src"], "b": dst, "n": 0, "sites": [], "tier": tier}
            )
            e["n"] += 1
            g.call_sites.append((r["src"], r["line"], dst))
            if len(e["sites"]) < MAX_SITES:
                e["sites"].append(f"{file}:{r['line']}:{r['col'] + 1}")
    g.rels["PY_CALLS"] = list(edges.values())


def read_flow(g: Graph, path: Path) -> None:
    """Control flow of Python functions (``pyblock`` / ``pyflow`` in flow.jsonl, schema 0.6).

    After ``read_python``: blocks of functions the facts know, their edges, and ``INTO`` from
    the block holding each resolved call to the callee's entry block."""
    if not path.exists():
        g.notes["flow_missing"] += 1
        return
    edges = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            r = json.loads(line)
            if r["t"] == "pyblock" and r["fn"] in g.py["PyFunc"]:
                if r["key"] == "entry" and r["id"] in g.blocks:
                    # a function defined twice under one name (e.g. a repeated test method):
                    # the later one's blocks overwrite the earlier one's, edges are a union
                    g.notes["flow_function_defined_twice"] += 1
                g.blocks[r["id"]] = {k: v for k, v in r.items() if k != "t" and v is not None}
            elif r["t"] == "pyflow":
                edges.append(r)
    g.rels["FLOW_CONTAINS"] = [
        {"a": b["fn"], "b": i} for i, b in g.blocks.items() if b["fn"] in g.py["PyFunc"]
    ]
    g.rels["NEXT"] += [
        {"a": e["a"], "b": e["b"], "kind": e["kind"]}
        for e in edges
        if e["a"] in g.blocks and e["b"] in g.blocks
    ]
    spans: dict[str, list[tuple[int, int, str]]] = defaultdict(list)
    for i, b in g.blocks.items():
        if b["kind"] not in ("entry", "exit"):
            spans[b["fn"]].append((b["line"], b["end"], i))
    into: dict[tuple[str, str], dict] = {}
    for src, line, dst in g.call_sites:
        if dst in g.py["PyClass"]:
            dst = f"{dst}.__init__"
        target = f"{dst}#entry"
        if target not in g.blocks:
            continue
        if src not in spans:  # a call from a module or class body: no blocks there
            g.notes["flow_call_outside_functions"] += 1
            continue
        hits = [(e - s, i) for s, e, i in spans[src] if s <= line <= e]
        if not hits:
            g.notes["flow_call_outside_blocks"] += 1
            continue
        a = min(hits)[1]
        row = into.setdefault((a, target), {"a": a, "b": target, "lines": []})
        row["lines"].append(line)
    g.rels["INTO"] += list(into.values())
    # state access by block (schema 0.7)
    acc: dict[tuple[str, str, str], dict] = {}
    for src, fid, write, ops, lines in g.attr_sites:
        if src not in spans:
            continue
        for line in lines:
            hits = [(e - s, i) for s, e, i in spans[src] if s <= line <= e]
            if not hits:
                g.notes["flow_attr_outside_blocks"] += 1
                continue
            key = ("FLOW_WRITES" if write else "FLOW_READS", min(hits)[1], fid)
            row = acc.setdefault(key, {"a": key[1], "b": fid, "lines": []})
            row["lines"].append(line)
            if write:
                row["ops"] = sorted({*row.get("ops", []), *ops})
    for (key, _, _), row in acc.items():
        g.rels[key].append(row)


def read_git(g: Graph, path: Path) -> None:
    if not path.exists():
        g.notes["git_missing"] += 1
        return
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            r = json.loads(line)
            if r["t"] == "churn":
                f = _file(g, r["file"])
                f |= {k: r[k] for k in ("commits", "added", "deleted", "first", "last", "authors")}
                f["top_authors"] = r.get("top_authors", [])
            elif r["t"] == "cochange":
                _file(g, r["a"])
                _file(g, r["b"])
                g.rels["CO_CHANGED"].append({"a": r["a"], "b": r["b"], "n": r["n"]})


def _first_record(path: Path) -> dict:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as fh:
        line = fh.readline()
    return json.loads(line) if line.strip() else {}


def run_project(run: Path) -> str:
    """The project a run belongs to: from its run records (runs before schema 0.4 have none:
    those are FreeCAD's)."""
    runs = run / "runs.jsonl"
    records = (
        [json.loads(x) for x in runs.read_text().splitlines() if x.strip()] if runs.exists() else []
    )
    records += [_first_record(run / "python.jsonl"), _first_record(run / "git.jsonl")]
    found = {r["project"] for r in records if r.get("project")}
    if len(found) > 1:
        raise ValueError(f"{run}: records of several projects: {sorted(found)}")
    return found.pop() if found else DEFAULT_PROJECT


def build_graph(run: Path, project: str | None = None, flow: bool | None = None) -> Graph:
    """``flow``: load control flow (flow.jsonl); None = as the profile's ``[flow] load`` says."""
    run = Path(run).expanduser()
    g = Graph(project=load_project(project or run_project(run)))
    runs_file = run / "runs.jsonl"
    runs = (
        [json.loads(x) for x in runs_file.read_text().splitlines() if x.strip()]
        if runs_file.exists()
        else []
    )
    last = runs[-1] if runs else {}
    others = [_first_record(run / "python.jsonl"), _first_record(run / "git.jsonl")]
    rev = (
        last.get("rev")
        or last.get("freecad_rev")
        or next((r["rev"] for r in others if r.get("rev")), "")
    )
    g.run = {
        "id": run.name,
        "project": g.project.name,
        "rev": rev,
        "freecad_rev": last.get("freecad_rev", ""),
        "compiler": last.get("compiler", ""),
        "libclang": last.get("libclang", ""),
        "parsed": last.get("started", ""),
    }
    read_cpp(g, run, flow is not False)
    read_python(g, run / "python.jsonl")
    if g.project.flow_load if flow is None else flow:
        read_flow(g, run / "flow.jsonl")
    read_git(g, run / "git.jsonl")
    for f in g.files.values():
        if not f["external"]:
            g.rels["MODULE_CONTAINS"].append({"a": f["module"], "b": f["path"]})
    return g
