"""Write a project's findings to the graph, replacing the last ones.

``:Finding`` nodes carry the project, so a load deletes them with the project's facts; this step
writes them again from the ledger every night, after the loads. ``:Rule`` nodes carry no project
(one rule serves every project) and are kept while some finding points at them.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict

from neo4j import Driver

from .catalogue import tags
from .ledger import Entry

WRITES_LABELS = {"Finding", "Rule"}
WRITES_RELS = {"FOUND_IN", "OF_RULE"}
BATCH = 5000


def rule_uid(tool: str, rule: str) -> str:
    return f"rule:{tool}:{rule}"


def read_functions(driver: Driver, db: str, project: str, files: list[str]) -> dict[str, list]:
    """C++ and Python function definitions in ``files``: file -> [(line, end, uid)]."""
    by_file: dict[str, list] = defaultdict(list)
    query = (
        "MATCH (fn:Function {project: $p}) WHERE fn.def AND fn.file IN $files "
        "RETURN fn.file AS file, fn.line AS line, fn.end AS end, fn.uid AS uid "
        "UNION ALL MATCH (fn:PyFunc {project: $p}) WHERE fn.file IN $files "
        "RETURN fn.file AS file, fn.line AS line, fn.end AS end, fn.uid AS uid"
    )
    for r in driver.execute_query(query, p=project, files=files, database_=db).records:
        if r["line"] is not None and r["end"] is not None:
            by_file[r["file"]].append((r["line"], r["end"], r["uid"]))
    for v in by_file.values():
        v.sort()
    return by_file


def innermost(functions: list[tuple[int, int, str]], line: int) -> str | None:
    """The uid of the smallest function whose lines hold ``line`` (functions sorted by line)."""
    best = None
    for start, end, uid in functions[: bisect_right(functions, (line, float("inf"), ""))]:
        if start <= line <= end and (best is None or end - start < best[0]):
            best = (end - start, uid)
    return best[1] if best else None


def rows(project: str, entries: list[Entry], day: str, functions: dict[str, list]) -> list[dict]:
    out = []
    for e in entries:
        f = e.finding
        fn = innermost(functions.get(f.file, []), f.line)
        out.append(
            {
                "uid": f"{project}:finding:{f.fingerprint}",
                "project": project,
                "fingerprint": f.fingerprint,
                "tool": f.tool,
                "rule": f.rule,
                "rule_uid": rule_uid(f.tool, f.rule),
                "file": f.file,
                "file_uid": f"{project}:{f.file}",
                "cpp_fn": fn if f.tool == "clang-tidy" else None,
                "py_fn": fn if f.tool == "ruff" else None,
                "line": f.line,
                "end": f.last,
                "col": f.col,
                "level": f.level,
                "message": f.message,
                "tags": tags(f.tool, f.rule),
                "state": e.state(day),
                "first_seen": e.first_seen,
                "last_seen": e.last_seen,
                "fixed_on": e.fixed_on,
                "standing": "found",
            }
        )
    return out


def write(driver: Driver, db: str, project: str, finding_rows: list[dict]) -> dict[str, int]:
    for label in sorted(WRITES_LABELS):
        driver.execute_query(
            f"CREATE CONSTRAINT {label.lower()}_uid IF NOT EXISTS "
            f"FOR (n:{label}) REQUIRE n.uid IS UNIQUE",
            database_=db,
        )
    rules = {}
    for r in finding_rows:
        rules[r["rule_uid"]] = {"uid": r["rule_uid"], "tool": r["tool"], "id": r["rule"],
                                "tags": r["tags"]}  # fmt: skip
    counts = {"findings": 0, "in_file": 0, "in_function": 0, "rules": len(rules)}
    with driver.session(database=db) as s:
        s.run(
            "MATCH (n:Finding {project: $p}) CALL (n) { DETACH DELETE n } IN TRANSACTIONS OF "
            "10000 ROWS",
            p=project,
        ).consume()
        s.run(
            "UNWIND $rules AS r MERGE (x:Rule {uid: r.uid}) SET x += r", rules=list(rules.values())
        ).consume()
        for i in range(0, len(finding_rows), BATCH):
            chunk = finding_rows[i : i + BATCH]
            rec = s.run(
                "UNWIND $rows AS r "
                "CREATE (n:Finding) SET n = r { .uid, .project, .fingerprint, .tool, .rule, "
                "  .file, .line, .end, .col, .level, .message, .tags, .state, .first_seen, "
                "  .last_seen, .fixed_on, .standing } "
                "WITH n, r MATCH (x:Rule {uid: r.rule_uid}) CREATE (n)-[:OF_RULE]->(x) "
                "WITH n, r OPTIONAL MATCH (f:File {uid: r.file_uid}) "
                "FOREACH (_ IN CASE WHEN f IS NULL THEN [] ELSE [1] END | "
                "  CREATE (n)-[:FOUND_IN]->(f)) "
                "WITH n, r, f OPTIONAL MATCH (c:Symbol {uid: r.cpp_fn}) "
                "WITH n, r, f, c OPTIONAL MATCH (py:PyFunc {uid: r.py_fn}) "
                "WITH n, f, coalesce(c, py) AS fn "
                "FOREACH (_ IN CASE WHEN fn IS NULL THEN [] ELSE [1] END | "
                "  CREATE (n)-[:FOUND_IN]->(fn)) "
                "RETURN count(n) AS n, count(f) AS f, count(fn) AS fn",
                rows=chunk,
            ).single()
            counts["findings"] += rec["n"]
            counts["in_file"] += rec["f"]
            counts["in_function"] += rec["fn"]
        s.run("MATCH (x:Rule) WHERE NOT (x)<-[:OF_RULE]-() DETACH DELETE x").consume()
    return counts
