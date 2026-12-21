"""Graph inputs and output for the source scan; the FreeCAD checkout must match the loaded run.

The scan reads source *text* at line ranges taken from the facts, so the checkout has to be the
revision those facts were parsed from - checked against Run.freecad_rev before anything is read.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from codegraph_schema.projects import load_project
from neo4j import Driver

from .lift import ROOTS
from .scan import GraphInputs, ScanResult, Span, build_scan

TYPE_LABELS = tuple(ROOTS)
ANY_TYPE = " OR ".join(f"t:{label}" for label in TYPE_LABELS)


def default_source() -> str:
    """The FreeCAD checkout: $FREECAD_SRC, else the freecad profile's resolved root
    ($CODEGRAPH_FREECAD_ROOT, [projects.freecad] root in the stream's file, or ~/src/FreeCAD)."""
    return os.environ.get("FREECAD_SRC") or str(load_project("freecad").root)


class RevisionMismatch(RuntimeError):
    pass


def check_revision(driver: Driver, db: str, source: Path, force: bool = False) -> str:
    """Return the run revision; raise unless the checkout is clean and at that commit."""
    rev = driver.execute_query(
        "MATCH (r:Run) WHERE coalesce(r.project, 'freecad') = 'freecad' RETURN r.freecad_rev "
        "AS rev LIMIT 1",
        database_=db,
    ).records
    if not rev:
        raise RevisionMismatch("no :Run node - load a run first (cg-load)")
    rev = rev[0]["rev"]
    want = rev.rsplit("-g", 1)[-1]

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(source), *args], capture_output=True, text=True, check=True
        ).stdout.strip()

    head = git("rev-parse", "HEAD")
    dirty = git("status", "--porcelain", "--untracked-files=no")
    if not force and (not head.startswith(want) or dirty):
        raise RevisionMismatch(
            f"checkout {source} is at {head[:12]}{' (modified)' if dirty else ''}, but the loaded "
            f"run parsed {rev}; check out that revision or pass --force"
        )
    return rev


def read_inputs(driver: Driver, db: str) -> tuple[GraphInputs, list[str]]:
    """Inputs from the lift's output (scan-made nodes excluded) and codegraph's facts."""
    with driver.session(database=db, default_access_mode="READ") as s:

        def rows(q: str):
            return list(s.run(q))

        labels = {
            r["n"]: r["l"]
            for r in rows(
                f"MATCH (t) WHERE ({ANY_TYPE}) AND t.source IS NULL "
                "RETURN t.type_name AS n, labels(t)[0] AS l"
            )
        }
        parents: dict[str, list[str]] = {}
        for r in rows(
            "MATCH (a)-[:DERIVES_FROM]->(b) WHERE a.source IS NULL "
            "RETURN a.type_name AS a, b.type_name AS b"
        ):
            parents.setdefault(r["a"], []).append(r["b"])
        type_files = {
            r["n"]: r["f"]
            for r in rows(
                "MATCH (t:DocumentObjectType)-[:IMPLEMENTED_BY]->(c:Class) "
                "WHERE t.source IS NULL RETURN t.type_name AS n, c.file AS f"
            )
        }
        vp_functions = [
            Span(r["q"], r["f"], r["l"], r["e"])
            for r in rows(
                "MATCH (f:Function {project: 'freecad', name: 'getViewProviderName'}) WHERE f.def "
                "RETURN f.qname AS q, f.file AS f, f.line AS l, f.end AS e"
            )
        ]
        constructors: dict[str, list[Span]] = {}
        for r in rows(
            f"MATCH (t)-[:IMPLEMENTED_BY]->(:Class)-[:CONTAINS]->(f:Function) "
            f"WHERE ({ANY_TYPE}) AND t.source IS NULL AND f.kind = 'CONSTRUCTOR' "
            "AND f.def RETURN t.type_name AS t, f.qname AS q, f.file AS f, "
            "f.line AS l, f.end AS e"
        ):
            constructors.setdefault(r["t"], []).append(Span(r["q"], r["f"], r["l"], r["e"]))
        class_usr = {
            r["q"]: r["u"]
            for r in rows(
                "MATCH (c:Class {project: 'freecad'}) WHERE c.def "
                "RETURN c.qname AS q, c.usr AS u ORDER BY u"
            )
        }
        type_usr = {
            r["q"]: r["u"]
            for r in rows(
                "MATCH (t:Type {project: 'freecad'}) RETURN t.qname AS q, t.usr AS u ORDER BY u"
            )
        }
        fields: dict[str, dict[str, str]] = {}
        for r in rows(
            "MATCH (t)-[d:DECLARES_PROPERTY]->(p:PropertyType) WHERE t.source IS NULL "
            "AND d.origin = 'cpp' AND d.field_in IS NULL "
            "RETURN t.type_name AS t, d.name AS n, p.type_name AS p"
        ):
            fields.setdefault(r["t"], {})[r["n"]] = r["p"]
        pyclass_ids = {
            r["i"] for r in rows("MATCH (c:PyClass {project: 'freecad'}) RETURN c.id AS i")
        }
        pymodule_files = [
            r["f"]
            for r in rows("MATCH (m:PyModule {project: 'freecad'}) RETURN m.file AS f ORDER BY f")
        ]
        modules = {
            r["f"]: r["u"]
            for r in rows("MATCH (m:PyModule {project: 'freecad'}) RETURN m.file AS f, m.uid AS u")
        }
        functions: dict[str, list[tuple[int, int, str, str]]] = {}
        for r in rows(
            "MATCH (f:Function {project: 'freecad'}) WHERE f.def RETURN f.file AS f, f.line AS l, "
            "f.end AS e, f.uid AS u, f.qname AS q UNION ALL "
            "MATCH (f:PyFunc {project: 'freecad'}) RETURN f.file AS f, f.line AS l, f.end AS e, "
            "f.uid AS u, f.id AS q"
        ):
            functions.setdefault(r["f"], []).append((r["l"], r["e"], r["u"], r["q"]))
        cpp_files = [
            r["p"]
            for r in rows(
                "MATCH (f:File {project: 'freecad', lang: 'cpp', external: false}) RETURN "
                "f.path AS p ORDER BY p"
            )
        ]
    return GraphInputs(
        labels,
        parents,
        type_files,
        vp_functions,
        constructors,
        class_usr,
        type_usr,
        pyclass_ids,
        pymodule_files,
        fields,
        functions,
        modules,
    ), cpp_files


def source_reader(source: Path):
    cache: dict[str, str | None] = {}

    def read(rel: str) -> str | None:
        if rel not in cache:
            p = source / rel
            cache[rel] = p.read_text(encoding="utf-8", errors="replace") if p.is_file() else None
        return cache[rel]

    return read


def write_scan(driver: Driver, db: str, r: ScanResult) -> dict[str, int]:
    """Replace the previous scan's output with ``r`` in one transaction."""
    driver.execute_query(
        "CREATE CONSTRAINT workbench_name IF NOT EXISTS FOR (n:Workbench) REQUIRE n.name IS UNIQUE",
        database_=db,
    )
    w: dict[str, int] = {}
    with driver.session(database=db) as s, s.begin_transaction() as tx:

        def run(q: str, **kw) -> int:
            rec = tx.run(q, **kw).single()
            return rec[0] if rec else 0

        # 1. remove the previous scan (idempotent re-run); the lift's own data stays
        run(
            f"MATCH (t) WHERE ({ANY_TYPE} OR t:Workbench) AND (t.source = 'scan' OR t:Workbench) "
            "DETACH DELETE t RETURN count(*)"
        )
        run(
            "MATCH ()-[x:HAS_VIEW_PROVIDER|BASED_ON|PROVIDES_TYPE|GUI_CLASS|CREATES]->() DELETE x "
            "RETURN count(*)"
        )
        run(
            "MATCH ()-[x:DECLARES_PROPERTY]->() WHERE x.field_in IS NOT NULL DELETE x "
            "RETURN count(*)"
        )
        run("MATCH ()-[x:DECLARES_PROPERTY]->() REMOVE x.group, x.doc RETURN count(*)")
        run(f"MATCH (t) WHERE {ANY_TYPE} REMOVE t.abstract RETURN count(*)")

        # 2. nodes
        for label in TYPE_LABELS:
            run(
                f"UNWIND $rows AS p CREATE (t:{label}) SET t = p RETURN count(*)",
                rows=[p for la, p in r.new_types if la == label],
            )
        w["types"] = len(r.new_types)
        w["Workbench"] = run(
            "UNWIND $rows AS p CREATE (w:Workbench) SET w = p RETURN count(*)", rows=r.workbenches
        )

        # 3. relationships between types (labels are known per row; match by key)
        def by_label(q: str, rows: list[dict], labels: tuple[str, ...] = TYPE_LABELS) -> int:
            return sum(run(q.format(L=la), rows=[x for x in rows if x["L"] == la]) for la in labels)

        w["DERIVES_FROM"] = by_label(
            "UNWIND $rows AS x MATCH (a:{L} {{type_name: x.a}}) MATCH (b:{L} {{type_name: x.b}}) "
            "CREATE (a)-[:DERIVES_FROM]->(b) RETURN count(*)",
            [{"L": la, "a": a, "b": b} for la, a, b in r.derives],
        )
        w["IMPLEMENTED_BY"] = by_label(
            "UNWIND $rows AS x MATCH (t:{L} {{type_name: x.t}}) MATCH (c:Symbol {{project: "
            "'freecad', usr: x.k}}) "
            "CREATE (t)-[:IMPLEMENTED_BY]->(c) RETURN count(*)",
            [{"L": la, "t": t, "k": k} for la, t, kind, k in r.implemented_by if kind == "Symbol"],
        )
        w["IMPLEMENTED_BY"] += by_label(
            "UNWIND $rows AS x MATCH (t:{L} {{type_name: x.t}}) MATCH (c:PyClass {{project: "
            "'freecad', id: x.k}}) "
            "CREATE (t)-[:IMPLEMENTED_BY]->(c) RETURN count(*)",
            [
                {"L": la, "t": t, "k": k}
                for la, t, kind, k in r.implemented_by
                if kind == "PyClass" and la != "Workbench"
            ],
        )
        w["IMPLEMENTED_BY"] += run(
            "UNWIND $rows AS x MATCH (w:Workbench {name: x.t}) MATCH (c:PyClass {project: "
            "'freecad', id: x.k}) "
            "CREATE (w)-[:IMPLEMENTED_BY]->(c) RETURN count(*)",
            rows=[{"t": t, "k": k} for la, t, _, k in r.implemented_by if la == "Workbench"],
        )
        w["abstract"] = by_label(
            "UNWIND $rows AS x MATCH (t:{L} {{type_name: x.t}}) SET t.abstract = true "
            "RETURN count(*)",
            [{"L": la, "t": t} for la, t in r.abstract],
        )
        w["HAS_VIEW_PROVIDER"] = run(
            "UNWIND $rows AS x MATCH (o:DocumentObjectType {type_name: x.o}) "
            "MATCH (v:ViewProviderType {type_name: x.v}) "
            "CREATE (o)-[:HAS_VIEW_PROVIDER {inherited: x.i, conditional: x.c}]->(v) "
            "RETURN count(*)",
            rows=[{"o": o, "v": v, "i": i, "c": c} for o, v, i, c in r.view_providers],
        )
        w["property group/doc"] = by_label(
            "UNWIND $rows AS x MATCH (t:{L} {{type_name: x.t}})"
            "-[d:DECLARES_PROPERTY {{name: x.n}}]->() "
            "SET d.group = x.g, d.doc = x.d RETURN count(DISTINCT d)",
            [{"L": la, "t": t, "n": n, "g": g, "d": d} for la, t, n, g, d in r.property_docs if la],
            labels=("DocumentObjectType", "ExtensionType", "ViewProviderType"),
        )
        reg = {(la, t, n): (pt, g, d, f) for la, t, n, pt, g, d, f in r.registered}
        w["inherited fields registered"] = by_label(
            "UNWIND $rows AS x MATCH (t:{L} {{type_name: x.t}}) "
            "MATCH (p:PropertyType {{type_name: x.p}}) CREATE (t)-[:DECLARES_PROPERTY "
            "{{name: x.n, origin: 'cpp', group: x.g, doc: x.d, field_in: x.f}}]->(p) "
            "RETURN count(*)",
            [
                {"L": la, "t": t, "n": n, "p": pt, "g": g, "d": d, "f": f}
                for (la, t, n), (pt, g, d, f) in reg.items()
            ],
            labels=("DocumentObjectType", "ExtensionType", "ViewProviderType"),
        )
        py_props = {(o, n): (pt, g, d) for o, n, pt, g, d in r.py_properties}
        w["Python properties"] = run(
            "UNWIND $rows AS x MATCH (t:DocumentObjectType {type_name: x.o}) "
            "MATCH (p:PropertyType {type_name: x.p}) "
            "CREATE (t)-[:DECLARES_PROPERTY {name: x.n, origin: 'python', group: x.g, doc: x.d}]"
            "->(p) "
            "RETURN count(*)",
            rows=[
                {"o": o, "n": n, "p": pt, "g": g, "d": d} for (o, n), (pt, g, d) in py_props.items()
            ],
        )
        w["BASED_ON"] = run(
            "UNWIND $rows AS x MATCH (a:DocumentObjectType {type_name: x.a}) "
            "MATCH (b:DocumentObjectType {type_name: x.b}) CREATE (a)-[:BASED_ON]->(b) "
            "RETURN count(*)",
            rows=[{"a": a, "b": b} for a, b in r.based_on],
        )
        w["GUI_CLASS"] = run(
            "UNWIND $rows AS x MATCH (w:Workbench {name: x.w}) MATCH (c:Symbol {project: "
            "'freecad', usr: x.u}) "
            "CREATE (w)-[:GUI_CLASS]->(c) RETURN count(*)",
            rows=[{"w": a, "u": u} for a, u in r.gui_class],
        )
        w["PROVIDES_TYPE"] = run(
            "UNWIND $rows AS x MATCH (w:Workbench {name: x.w}) "
            "MATCH (t:DocumentObjectType {type_name: x.t}) CREATE (w)-[:PROVIDES_TYPE]->(t) "
            "RETURN count(*)",
            rows=[{"w": a, "t": t} for a, t in r.provides],
        )

        rows = [
            {"u": u, "t": t, "how": how, "sites": sites} for (u, t, how), sites in r.creates.items()
        ]
        w["CREATES"] = sum(
            run(
                f"UNWIND $rows AS x MATCH (c:{label} {{uid: x.u}}) "
                "MATCH (t:DocumentObjectType {type_name: x.t}) "
                "CREATE (c)-[:CREATES {how: x.how, n: size(x.sites), sites: x.sites}]->(t) "
                "RETURN count(*)",
                rows=rows,
            )
            for label in ("Symbol", "PyFunc", "PyModule")
        )

        expected = {
            "CREATES": len(r.creates),
            "DERIVES_FROM": len(r.derives),
            "HAS_VIEW_PROVIDER": len(r.view_providers),
            "BASED_ON": len(r.based_on),
            "GUI_CLASS": len(r.gui_class),
            "PROVIDES_TYPE": len(r.provides),
            "Workbench": len(r.workbenches),
            "IMPLEMENTED_BY": len(r.implemented_by),
            "Python properties": len(py_props),
            "inherited fields registered": len(reg),
        }
        bad = {k: (v, w[k]) for k, v in expected.items() if w[k] != v}
        if bad:
            tx.rollback()
            raise RuntimeError(f"rolled back: expected vs written differ {bad}")
        tx.commit()
    return w


def scan_types(
    driver: Driver, db: str, source: Path | None = None, force: bool = False
) -> dict[str, int]:
    """Check the revision, scan, write: the ``scan-types`` post-load step of cg-load."""
    source = Path(source or default_source())
    check_revision(driver, db, source, force)
    g, cpp_files = read_inputs(driver, db)
    result = build_scan(g, source_reader(source), cpp_files)
    return write_scan(driver, db, result) | {
        f"unmatched: {k}": v for k, v in result.unmatched.items()
    }
