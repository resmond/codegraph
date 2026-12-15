"""Write the lineage model to the graph: replaced whole, in one transaction.

Runs after the night run's loads (a load deletes its :Run and with it the run's links here).
"""

from __future__ import annotations

from neo4j import Driver

from .lineage import WRITES_LABELS

NODES = [
    ("tools", "ParseTool"),
    ("elements", "ToolElement"),
    ("options", "ToolOption"),
    ("kinds", "FactKind"),
    ("builds", "BuildOption"),
    ("stages", "Stage"),
]


LINKS_ONLY = {"limits"}  # row keys written as links, not properties


def _props(row: dict) -> dict:
    """Neo4j properties: no nulls, lists of strings only."""
    return {
        k: v
        for k, v in row.items()
        if v is not None and not isinstance(v, dict) and k not in LINKS_ONLY
    }


def write(driver: Driver, db: str, m: dict) -> dict[str, int]:
    for _, label in NODES:
        driver.execute_query(
            f"CREATE CONSTRAINT {label.lower()}_id IF NOT EXISTS "
            f"FOR (n:{label}) REQUIRE n.id IS UNIQUE",
            database_=db,
        )
    runs = [
        {"project": p, "tools": ts, "builds": [b["id"] for b in m["builds"] if b["project"] == p]}
        for p, ts in m["uses"].items()
    ]
    want = {key: len(m[key]) for key, _ in NODES} | {
        "offers": len(m["elements"]) + len(m["options"]),
        "feeds": len(m["feeds"]),
        "limits": sum(len(b["limits"]) for b in m["builds"]),
        "makes": len(m["makes"]),
        "takes": len(m["takes"]),
        "stage_tools": len(m["stage_tools"]),
    }
    got: dict[str, int] = {}
    with driver.session(database=db) as s, s.begin_transaction() as tx:
        where = " OR ".join(f"n:{label}" for label in sorted(WRITES_LABELS))
        tx.run(f"MATCH (n) WHERE {where} DETACH DELETE n").consume()
        for key, label in NODES:
            got[key] = tx.run(
                f"UNWIND $rows AS r CREATE (n:{label}) SET n = r RETURN count(n) AS c",
                rows=[_props(r) for r in m[key]],
            ).single()["c"]
        got["offers"] = (
            tx.run(
                "UNWIND $rows AS r MATCH (t:ParseTool {id: r.tool}), (e:ToolElement {id: r.id}) "
                "CREATE (t)-[:OFFERS]->(e) RETURN count(*) AS c",
                rows=[{"tool": e["tool"], "id": e["id"]} for e in m["elements"]],
            ).single()["c"]
            + tx.run(
                "UNWIND $rows AS r MATCH (t:ParseTool {id: r.tool}), (o:ToolOption {id: r.id}) "
                "CREATE (t)-[:HAS_OPTION]->(o) RETURN count(*) AS c",
                rows=[{"tool": o["tool"], "id": o["id"]} for o in m["options"]],
            ).single()["c"]
        )
        got["feeds"] = tx.run(
            "UNWIND $rows AS r MATCH (e:ToolElement {id: r.element}), (k:FactKind {id: r.kind}) "
            "CREATE (e)-[:FEEDS]->(k) RETURN count(*) AS c",
            rows=m["feeds"],
        ).single()["c"]
        got["limits"] = tx.run(
            "UNWIND $rows AS r MATCH (b:BuildOption {id: r.build}), (t:ParseTool {id: r.tool}) "
            "CREATE (b)-[:LIMITS]->(t) RETURN count(*) AS c",
            rows=[{"build": b["id"], "tool": t} for b in m["builds"] for t in b["limits"]],
        ).single()["c"]
        for key, rel, end, field in (
            ("makes", "MAKES", "FactKind", "kind"),
            ("takes", "TAKES", "FactKind", "kind"),
            ("stage_tools", "USES_TOOL", "ParseTool", "tool"),
        ):
            got[key] = tx.run(
                f"UNWIND $rows AS r MATCH (s:Stage {{id: r.stage}}), (x:{end} {{id: r.{field}}}) "
                f"CREATE (s)-[:{rel}]->(x) RETURN count(*) AS c",
                rows=m[key],
            ).single()["c"]
        if got != want:
            tx.rollback()
            raise RuntimeError(f"rolled back: wrote {got}, expected {want}")
        got["runs"] = tx.run(
            "UNWIND $rows AS r MATCH (run:Run {project: r.project}) "
            "CALL (run, r) { UNWIND r.tools AS t MATCH (x:ParseTool {id: t}) "
            "  CREATE (run)-[:PARSED_WITH]->(x) } "
            "CALL (run, r) { UNWIND r.builds AS b MATCH (x:BuildOption {id: b}) "
            "  CREATE (run)-[:BUILT_WITH]->(x) } "
            "RETURN count(DISTINCT run) AS c",
            rows=runs,
        ).single()["c"]
        tx.commit()
    return got
