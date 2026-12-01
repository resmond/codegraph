"""Load annotation files into Neo4j as an overlay (replacing the previous overlay)."""

from __future__ import annotations

import os
from pathlib import Path

from neo4j import Driver

from .model import read_all

REPO = Path(__file__).resolve().parents[4]
DEFAULT_ROOT = Path(os.environ.get("CODEGRAPH_ANNOTATIONS", REPO / "annotations"))
NODE_FIELDS = (
    "id",
    "kind",
    "proposal",
    "key",
    "symbol",
    "declaration",
    "rationale",
    "evidence_query",
    "status",
    "reviewer",
    "review_note",
)


def overlay_rows(root: Path) -> list[dict]:
    rows = []
    for a in read_all(root):
        d = a.data
        row = {k: d.get(k) for k in NODE_FIELDS}
        path = a.path.relative_to(REPO) if REPO in a.path.parents else a.path
        row |= {
            "anchor_file": d["anchor"]["file"],
            "anchor_line": d["anchor"]["line"],
            "path": str(path),
            "project": d.get("project") or "freecad",  # schema 0.4: keys are per project
        }
        change = d.get("change") or {}
        row |= {f"change_{k}": v for k, v in change.items() if isinstance(v, str | int)}
        rows.append(row)
    return rows


def load_overlay(driver: Driver, db: str, root: Path | None = None) -> dict[str, int]:
    """Replace all :Annotation nodes with the files under ``root``; link them to their symbols.

    The ``annotations`` post-load step of cg-load. Keys that no longer resolve are loaded with
    ``orphan: true`` (reported, never dropped).
    """
    rows = overlay_rows(Path(root or DEFAULT_ROOT))
    driver.execute_query(
        "CREATE CONSTRAINT annotation_id IF NOT EXISTS FOR (n:Annotation) REQUIRE n.id IS UNIQUE",
        database_=db,
    )
    with driver.session(database=db) as s, s.begin_transaction() as tx:
        tx.run("MATCH (a:Annotation) DETACH DELETE a").consume()
        created = tx.run(
            "UNWIND $rows AS r CREATE (a:Annotation:RefactorProposal) SET a = r "
            "RETURN count(a) AS c",
            rows=rows,
        ).single()["c"]
        linked = tx.run(
            "MATCH (a:RefactorProposal) MATCH (s:Symbol {project: a.project, usr: a.key}) "
            "CREATE (a)-[:PROPOSAL_TARGETS]->(s) RETURN count(*) AS c"
        ).single()["c"]
        orphans = tx.run(
            "MATCH (a:RefactorProposal) WHERE NOT (a)-[:PROPOSAL_TARGETS]->() "
            "SET a.orphan = true RETURN count(a) AS c"
        ).single()["c"]
        if created != len(rows) or linked + orphans != created:
            tx.rollback()
            raise RuntimeError(
                f"rolled back: {len(rows)} files, {created} nodes, "
                f"{linked} linked, {orphans} orphans"
            )
        tx.commit()
    return {"annotations": created, "PROPOSAL_TARGETS": linked, "orphans": orphans}
