"""Write a ``model.Graph`` into Neo4j: replace one project's facts, bulk-create in batches.

Schema 0.4 (several projects in one database): every fact node gets ``project`` and
``uid = "<project>:<key>"``; uniqueness is on ``uid`` (``usr``, ``path``, ``id`` repeat across
projects: two projects can both have ``c:@S@Polygon`` or ``src/main.cpp``). A load deletes
only nodes carrying its own project (``n.project``), and never annotations (decision §2: facts
are regenerable, human annotations are not). Anything else in the database - nodes without a
codegraph project, such as other tools' data or saved dashboards - is never touched. The type
lift replaces its own nodes itself. Constraints come before the data so relationship MATCHes
use the indexes.
"""

from __future__ import annotations

import time
from collections import defaultdict
from collections.abc import Callable, Iterable
from datetime import UTC, datetime

from neo4j import Driver

from .model import Graph

FACT_LABELS = (
    "Symbol",
    "File",
    "Module",
    "PyModule",
    "PyClass",
    "PyFunc",
    "PyExternal",
    "BasicBlock",
    "PyField",
)
CONSTRAINTS = [(label, "uid") for label in FACT_LABELS] + [("Run", "id")]
# schema <= 0.3 keyed on these; unique only within one project, so dropped (indexes instead)
OLD_CONSTRAINTS = [
    "symbol_usr",
    "file_path",
    "module_name",
    "pymodule_id",
    "pyclass_id",
    "pyfunc_id",
    "pyexternal_id",
]
INDEXES = [
    *[(label, "project") for label in FACT_LABELS],
    ("Symbol", "usr"),
    ("File", "path"),
    ("Module", "name"),
    ("PyModule", "id"),
    ("PyClass", "id"),
    ("PyFunc", "id"),
    ("PyExternal", "id"),
    ("PyField", "id"),
    ("Run", "project"),
    ("Symbol", "name"),
    ("Symbol", "qname"),
    ("Symbol", "kind"),
    ("File", "module"),
    ("PyFunc", "name"),
    ("PyClass", "name"),
    ("BasicBlock", "fn"),
]

# rel key in Graph.rels -> (Cypher type, source match, target match); r.a / r.b are uids
REL_SPECS = {
    "MODULE_CONTAINS": ("CONTAINS", "(a:Module {uid: r.a})", "(b:File {uid: r.b})"),
    "DECLARED_IN": ("DECLARED_IN", "(a:Symbol {uid: r.a})", "(b:File {uid: r.b})"),
    "CONTAINS_SYM": ("CONTAINS", "(a:Symbol {uid: r.a})", "(b:Symbol {uid: r.b})"),
    "CALLS": ("CALLS", "(a:Symbol {uid: r.a})", "(b:Symbol {uid: r.b})"),
    "USES_TYPE": ("USES_TYPE", "(a:Symbol {uid: r.a})", "(b:Symbol {uid: r.b})"),
    "INHERITS": ("INHERITS", "(a:Symbol {uid: r.a})", "(b:Symbol {uid: r.b})"),
    "OVERRIDES": ("OVERRIDES", "(a:Symbol {uid: r.a})", "(b:Symbol {uid: r.b})"),
    "REFERENCES": ("REFERENCES", "(a:Symbol {uid: r.a})", "(b:Symbol {uid: r.b})"),
    "WRITES": ("WRITES", "(a:Symbol {uid: r.a})", "(b:Symbol {uid: r.b})"),
    "READS": ("READS", "(a:Symbol {uid: r.a})", "(b:Symbol {uid: r.b})"),
    "INCLUDES": ("INCLUDES", "(a:File {uid: r.a})", "(b:File {uid: r.b})"),
    "CO_CHANGED": ("CO_CHANGED", "(a:File {uid: r.a})", "(b:File {uid: r.b})"),
    "PY_DECLARED_IN": ("DECLARED_IN", "(a:PyModule {uid: r.a})", "(b:File {uid: r.b})"),
    # {la}/{lb}: the endpoint labels the model put on each row (Python ids span labels)
    "PY_CONTAINS": ("CONTAINS", "(a:{la} {{uid: r.a}})", "(b:{lb} {{uid: r.b}})"),
    "IMPORTS": ("IMPORTS", "(a:{la} {{uid: r.a}})", "(b:{lb} {{uid: r.b}})"),
    "PY_CALLS": ("CALLS", "(a:{la} {{uid: r.a}})", "(b:{lb} {{uid: r.b}})"),
    # state access (schema 0.7)
    "PY_FIELD": ("CONTAINS", "(a:{la} {{uid: r.a}})", "(b:{lb} {{uid: r.b}})"),
    "PY_WRITES": ("WRITES", "(a:{la} {{uid: r.a}})", "(b:{lb} {{uid: r.b}})"),
    "PY_READS": ("READS", "(a:{la} {{uid: r.a}})", "(b:{lb} {{uid: r.b}})"),
    "FLOW_WRITES": ("WRITES", "(a:BasicBlock {uid: r.a})", "(b:PyField {uid: r.b})"),
    "FLOW_READS": ("READS", "(a:BasicBlock {uid: r.a})", "(b:PyField {uid: r.b})"),
    # C++ control flow (schema 0.7)
    "CPP_FLOW_CONTAINS": ("CONTAINS", "(a:Symbol {uid: r.a})", "(b:BasicBlock {uid: r.b})"),
    "CPP_FLOW_WRITES": ("WRITES", "(a:BasicBlock {uid: r.a})", "(b:Symbol {uid: r.b})"),
    "CPP_FLOW_READS": ("READS", "(a:BasicBlock {uid: r.a})", "(b:Symbol {uid: r.b})"),
    # control flow (schema 0.6)
    "FLOW_CONTAINS": ("CONTAINS", "(a:PyFunc {uid: r.a})", "(b:BasicBlock {uid: r.b})"),
    "NEXT": ("NEXT", "(a:BasicBlock {uid: r.a})", "(b:BasicBlock {uid: r.b})"),
    "INTO": ("INTO", "(a:BasicBlock {uid: r.a})", "(b:BasicBlock {uid: r.b})"),
}
REL_PROPS = {
    "CALLS": ["n", "sites"],
    "REFERENCES": ["n", "sites"],
    "WRITES": ["n", "sites", "ops"],
    "READS": ["n", "sites"],
    "INHERITS": ["access"],
    "CO_CHANGED": ["n"],
    "IMPORTS": ["how", "names"],
    "PY_CALLS": ["n", "sites", "tier"],
    "PY_WRITES": ["n", "lines", "ops"],
    "PY_READS": ["n", "lines"],
    "FLOW_WRITES": ["lines", "ops"],
    "FLOW_READS": ["lines"],
    "CPP_FLOW_WRITES": ["lines", "ops"],
    "CPP_FLOW_READS": ["lines"],
    "NEXT": ["kind"],
    "INTO": ["lines"],
}

Log = Callable[[str], None]


def _batches(rows: list, size: int) -> Iterable[list]:
    for i in range(0, len(rows), size):
        yield rows[i : i + size]


def _write(driver: Driver, db: str, query: str, rows: list, size: int) -> int:
    n = 0
    for chunk in _batches(rows, size):
        driver.execute_query(query, rows=chunk, database_=db)
        n += len(chunk)
    return n


# Codegraph's own labels a reload never deletes, although they carry a project: human
# annotations (decision §2). Nodes without a codegraph project are outside the wipe altogether.
KEEP_LABELS = ("Annotation",)


def wipe_facts(driver: Driver, db: str, log: Log, project: str = "freecad") -> None:
    """Delete one project's fact nodes: those with ``project = <project>``, except annotations."""
    t = time.time()
    keep = " OR ".join(f"n:{label}" for label in KEEP_LABELS)
    with driver.session(database=db) as s:
        s.run(
            f"MATCH (n) WHERE n.project = $p AND NOT ({keep}) "
            "CALL (n) { DETACH DELETE n } IN TRANSACTIONS OF 10000 ROWS",
            p=project,
        ).consume()
    log(f"deleted {project} fact nodes ({time.time() - t:.0f} s)")


def ensure_schema(driver: Driver, db: str) -> None:
    for name in OLD_CONSTRAINTS:
        driver.execute_query(f"DROP CONSTRAINT {name} IF EXISTS", database_=db)
    for label, prop in CONSTRAINTS:
        driver.execute_query(
            f"CREATE CONSTRAINT {label.lower()}_{prop} IF NOT EXISTS "
            f"FOR (n:{label}) REQUIRE n.{prop} IS UNIQUE",
            database_=db,
        )
    for label, prop in INDEXES:
        driver.execute_query(
            f"CREATE INDEX {label.lower()}_{prop} IF NOT EXISTS FOR (n:{label}) ON (n.{prop})",
            database_=db,
        )
    driver.execute_query("CALL db.awaitIndexes(300)", database_=db)


def load(driver: Driver, g: Graph, db: str = "neo4j", batch: int = 5000, log: Log = print) -> dict:
    t0 = time.time()
    p = g.project.name
    ensure_schema(driver, db)  # first: the delete and the matches below use these indexes
    wipe_facts(driver, db, log, p)

    def tag(rows: Iterable[dict], key: str) -> list[dict]:
        return [r | {"project": p, "uid": f"{p}:{r[key]}"} for r in rows]

    def uids(rows: list[dict]) -> list[dict]:
        return [r | {"a": f"{p}:{r['a']}", "b": f"{p}:{r['b']}"} for r in rows]

    def step(name: str, query: str, rows: list) -> None:
        t = time.time()
        n = _write(driver, db, query, rows, batch)
        log(f"{name:<22} {n:>9,}  {time.time() - t:6.1f} s")

    modules = sorted({f["module"] for f in g.files.values() if not f["external"]})
    step(
        "Module",
        "UNWIND $rows AS r CREATE (n:Module) SET n = r",
        tag(({"name": m} for m in modules), "name"),
    )
    step("File", "UNWIND $rows AS r CREATE (n:File) SET n = r", tag(g.files.values(), "path"))

    by_label: dict[str, list[dict]] = defaultdict(list)
    for s in g.symbols.values():
        props = {k: v for k, v in s.items() if k != "label"}
        by_label[s["label"]].append(props)
    for label, rows in sorted(by_label.items()):
        q = f"UNWIND $rows AS r CREATE (n:Symbol:{label}) SET n = r"
        step(f"Symbol:{label}", q, tag(rows, "usr"))
    step(
        "Symbol:External",
        "UNWIND $rows AS r CREATE (n:Symbol:External) SET n = r, n.external = true",
        tag(g.externals.values(), "usr"),
    )
    for label, nodes in g.py.items():
        step(label, f"UNWIND $rows AS r CREATE (n:{label}) SET n = r", tag(nodes.values(), "id"))
    if g.blocks:
        step(
            "BasicBlock",
            "UNWIND $rows AS r CREATE (n:BasicBlock) SET n = r",
            tag(g.blocks.values(), "id"),
        )

    for key, (rtype, a, b) in REL_SPECS.items():
        rows = uids(g.rels.get(key, []))
        props = REL_PROPS.get(key, [])
        sets = " SET " + ", ".join(f"x.{p} = r.{p}" for p in props) if props else ""
        groups: dict[tuple, list] = defaultdict(list)
        for r in rows:
            groups[(r.get("la"), r.get("lb"))].append(r)
        for (la, lb), grp in sorted(groups.items(), key=lambda kv: str(kv[0])):
            ma, mb = (a.format(la=la, lb=lb), b.format(la=la, lb=lb)) if la else (a, b)
            q = f"UNWIND $rows AS r MATCH {ma} MATCH {mb} CREATE (a)-[x:{rtype}]->(b){sets}"
            step(f"-[{key}]->" + (f" {la}->{lb}" if la else ""), q, grp)

    run = g.run | {"loaded": datetime.now(UTC).isoformat(timespec="seconds")}
    run |= {f"n_{k.replace(' ', '_').replace(':', '_')}": v for k, v in g.counts().items()}
    driver.execute_query("MATCH (n:Run {id: $id}) DETACH DELETE n", id=run["id"], database_=db)
    driver.execute_query("CREATE (n:Run) SET n = $run", run=run, database_=db)
    total = time.time() - t0
    log(f"loaded in {total / 60:.1f} min")
    return run


def verify(driver: Driver, db: str = "neo4j", project: str | None = None) -> dict[str, int]:
    """Node counts per label and relationship counts per type, from the database (one
    project's, when given)."""
    out: dict[str, int] = {}
    where = "WHERE n.project = $p " if project else ""
    recs, _, _ = driver.execute_query(
        f"MATCH (n) {where}UNWIND labels(n) AS l RETURN l, count(*) AS c ORDER BY l",
        p=project,
        database_=db,
    )
    out |= {r["l"]: r["c"] for r in recs}
    recs, _, _ = driver.execute_query(
        "MATCH (n)-[x]->() " + where + "RETURN type(x) AS t, count(*) AS c ORDER BY t",
        p=project,
        database_=db,
    )
    out |= {f"rel {r['t']}": r["c"] for r in recs}
    return out
