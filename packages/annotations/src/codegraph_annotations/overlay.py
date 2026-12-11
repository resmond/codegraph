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


TRACE_FIELDS = ("id", "kind", "name", "key", "project", "note", "status")


def _path(p: Path) -> str:
    return str(p.relative_to(REPO) if REPO in p.parents else p)


def trace_rows(root: Path) -> list[dict]:
    """Trace-points (schema 0.6) as node rows: ``address`` = ``<function id>#<name>``."""
    rows = []
    for a in read_all(root):
        d = a.data
        if d["kind"] != "trace-point":
            continue
        row = {k: d.get(k) for k in TRACE_FIELDS}
        row |= {
            "address": f"{d['key']}#{d['name']}",
            "anchor_file": d["anchor"]["file"],
            "anchor_line": d["anchor"]["line"],
            "anchor_quote": d["anchor"].get("quote"),
            "watch": [str(w) for w in d.get("watch") or []],
            "path": _path(a.path),
        }
        rows.append({k: v for k, v in row.items() if v is not None})
    return rows


def overlay_rows(root: Path) -> list[dict]:
    """Refactor proposals as node rows."""
    rows = []
    for a in read_all(root):
        d = a.data
        if d["kind"] != "refactor-proposal":
            continue
        row = {k: d.get(k) for k in NODE_FIELDS}
        path = _path(a.path)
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
    root = Path(root or DEFAULT_ROOT)
    rows, traces = overlay_rows(root), trace_rows(root)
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
        tp = tx.run(
            "UNWIND $rows AS r CREATE (a:Annotation:TracePoint) SET a = r RETURN count(a) AS c",
            rows=traces,
        ).single()["c"]
        # AT the smallest block of that function holding the anchor line (schema 0.6)
        at = tx.run(
            "MATCH (t:TracePoint) "
            "MATCH (b:BasicBlock {project: t.project, fn: t.key}) "
            "WHERE b.line <= t.anchor_line <= b.end AND NOT b.kind IN ['entry', 'exit'] "
            "WITH t, b ORDER BY b.end - b.line "
            "WITH t, head(collect(b)) AS b CREATE (t)-[:AT]->(b) RETURN count(*) AS c"
        ).single()["c"]
        tp_orphans = tx.run(
            "MATCH (t:TracePoint) WHERE NOT (t)-[:AT]->() SET t.orphan = true RETURN count(t) AS c"
        ).single()["c"]
        if (
            created != len(rows)
            or linked + orphans != created
            or tp != len(traces)
            or at + tp_orphans != tp
        ):
            tx.rollback()
            raise RuntimeError(
                f"rolled back: {len(rows)} proposals, {created} nodes, "
                f"{linked} linked, {orphans} orphans; {len(traces)} trace-points, "
                f"{tp} nodes, {at} AT, {tp_orphans} orphans"
            )
        tx.commit()
    return {
        "annotations": created + tp,
        "PROPOSAL_TARGETS": linked,
        "orphans": orphans,
        "trace_points": tp,
        "AT": at,
        "trace_point_orphans": tp_orphans,
    }
