"""Read the links between a project's code, and write the structure back, replacing the last one."""

from __future__ import annotations

from types import SimpleNamespace

from neo4j import Driver

from .rules import WEIGHTS

WRITES_LABELS = {"Cluster"}
FILE_PROPS = ("unit", "users", "users_outside", "unit_lines", "cluster")
CPP_RELS = ("INHERITS", "CALLS", "REFERENCES", "READS", "WRITES", "USES_TYPE")
PY_RELS = {"PY_CALLS": "CALLS", "PY_READS": "READS", "PY_WRITES": "WRITES"}
PY_LABELS = ("PyModule", "PyClass", "PyFunc", "PyField")


def read_facts(driver: Driver, db: str, project: str) -> SimpleNamespace:
    """The loaded facts the rules need, shaped like ``codegraph_store.model.Graph``."""
    g = SimpleNamespace(files={}, symbols={}, py={k: {} for k in PY_LABELS}, rels={})
    with driver.session(database=db, default_access_mode="READ", fetch_size=20000) as s:

        def rows(query: str) -> list[dict]:
            return s.run(query, p=project).data()

        for r in rows(
            "MATCH (f:File {project: $p}) RETURN f.path AS path, f.module AS module, "
            "f.external AS external, f.test AS test, f.generated AS generated, "
            "f.commits AS commits"
        ):
            g.files[r["path"]] = r
        for r in rows(
            "MATCH (x:Symbol {project: $p}) WHERE NOT x:External "
            "RETURN x.usr AS usr, x.file AS file, x.def AS def, x.locs AS locs, "
            "x.lines AS lines, [l IN labels(x) WHERE l <> 'Symbol'][0] AS label"
        ):
            g.symbols[r["usr"]] = r
        for label in PY_LABELS:
            for r in rows(
                f"MATCH (n:{label} {{project: $p}}) "
                "RETURN n.id AS id, n.file AS file, n.cls AS cls, n.lines AS lines"
            ):
                g.py[label][r["id"]] = r
        for rel in CPP_RELS:
            g.rels[rel] = rows(
                f"MATCH (a:Symbol {{project: $p}})-[r:{rel}]->(b:Symbol) WHERE NOT b:External "
                "RETURN a.usr AS a, b.usr AS b, r.n AS n"
            )
        ends = "PyModule|PyClass|PyFunc|PyField"  # not BasicBlock: its links repeat these
        for key, rel in PY_RELS.items():
            g.rels[key] = rows(
                f"MATCH (a:{ends} {{project: $p}})-[r:{rel}]->(b:{ends}) "
                "RETURN a.id AS a, b.id AS b, r.n AS n"
            )
    assert set(g.rels) <= set(WEIGHTS)
    return g


def write(
    driver: Driver, db: str, project: str, files: list[dict], clusters: list[dict]
) -> dict[str, int]:
    """Replace the project's clusters and file properties in one transaction."""
    driver.execute_query(
        "CREATE CONSTRAINT cluster_uid IF NOT EXISTS FOR (n:Cluster) REQUIRE n.uid IS UNIQUE",
        database_=db,
    )
    with driver.session(database=db) as s, s.begin_transaction() as tx:
        tx.run("MATCH (c:Cluster {project: $p}) DETACH DELETE c", p=project).consume()
        gone = ", ".join(f"f.{k}" for k in FILE_PROPS)
        tx.run(
            f"MATCH (f:File {{project: $p}}) WHERE f.unit IS NOT NULL REMOVE {gone}", p=project
        ).consume()
        n_files = tx.run(
            "UNWIND $rows AS r MATCH (f:File {uid: r.uid}) SET f += r RETURN count(f) AS c",
            rows=files,
        ).single()["c"]
        n_clusters = tx.run(
            "UNWIND $rows AS r CREATE (c:Cluster) SET c = r RETURN count(c) AS c", rows=clusters
        ).single()["c"]
        if (n_files, n_clusters) != (len(files), len(clusters)):
            tx.rollback()
            raise RuntimeError(
                f"rolled back: {n_files} of {len(files)} files, "
                f"{n_clusters} of {len(clusters)} clusters written"
            )
        tx.commit()
    return {"files": n_files, "clusters": n_clusters}
