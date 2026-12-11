"""cg-check-results: gate a results collection (L2 tags) before anything shows or loads it.

    uv run cg-check-results ~/.cache/codegraph/llm-runs/<run> [--no-graph] [--strict]

A results collection is a run directory with ``records.jsonl``, one record per judged node, as
a job (LLM, static rules, a classifier) wrote it (qt-graphkit D26). Before a record becomes a
tag in the view or the graph, it must pass two checks (research R38, schema-gated tags):

1. **Schema:** the job's LinkML schema, ``packages/schema/linkml/jobs/<job>.yaml`` (the job from
   the records' ``provenance.job``), validated with LinkML's own validator (closed: unknown
   fields are errors). An answer missing, a value outside an enum, a malformed ``file:line``:
   rejected.
2. **Graph:** the uid names a node in codegraph's Neo4j (rejected if not), and the record was
   judged at the revision loaded for its project (``stale`` if not: shown and marked, D26).

Resumed runs append, so the last record per uid is the one checked. The result goes to
``gate.jsonl`` beside ``records.jsonl`` (uid, status ``accepted`` | ``stale`` | ``rejected``,
reasons); ``records.jsonl`` is never changed. Exit 1 with ``--strict`` when any is rejected.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
JOBS = REPO / "packages" / "schema" / "linkml" / "jobs"


def schema_for(job: str) -> Path:
    p = JOBS / f"{job.replace('-', '_')}.yaml"
    if not p.exists():
        raise SystemExit(f"no schema for job {job!r}: expected {p}")
    return p


def read_records(run: Path) -> list[dict]:
    """The last record per uid, in first-seen order."""
    last: dict[str, dict] = {}
    with (run / "records.jsonl").open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                r = json.loads(line)
                last[r.get("uid", f"?{len(last)}")] = r
    return list(last.values())


def schema_problems(schema: Path) -> Callable[[dict], list[str]]:
    try:
        from linkml.validator import Validator
        from linkml.validator.plugins import JsonschemaValidationPlugin
    except ImportError as exc:  # a dev dependency of the workspace
        raise SystemExit("cg-check-results needs linkml (uv sync installs it)") from exc
    v = Validator(str(schema), validation_plugins=[JsonschemaValidationPlugin(closed=True)])

    def check(record: dict) -> list[str]:
        return [f"schema: {x.message}" for x in v.iter_results(record, "Record")]

    return check


def gate(
    records: list[dict],
    check: Callable[[dict], list[str]],
    nodes: dict[str, list[str]] | None = None,
    revisions: dict[str, str] | None = None,
) -> list[dict]:
    """One gate row per record. ``nodes``: uid -> labels of the nodes found (None: no graph
    check); ``revisions``: project -> loaded revision."""
    out = []
    for r in records:
        uid = r.get("uid", "")
        reasons = check(r)
        status = "rejected" if reasons else "accepted"
        if nodes is not None and uid not in nodes:
            reasons.append("graph: no node with this uid")
            status = "rejected"
        rev = (r.get("provenance") or {}).get("revision")
        project = uid.split(":", 1)[0]
        if status == "accepted" and revisions and rev and revisions.get(project) not in (None, rev):
            status = "stale"
            reasons.append(f"stale: judged at {rev}, graph has {revisions[project]}")
        out.append({"uid": uid, "status": status, "reasons": reasons})
    return out


def _graph(uids: list[str]) -> tuple[dict[str, list[str]], dict[str, str]]:
    from neo4j import READ_ACCESS, GraphDatabase

    from . import settings

    conn = settings.resolve()
    with GraphDatabase.driver(conn.uri, auth=conn.credentials()) as d:
        with d.session(database=conn.database, default_access_mode=READ_ACCESS) as s:
            nodes = {
                r["uid"]: r["labels"]
                for r in s.run(
                    "UNWIND $uids AS u MATCH (n {uid: u}) RETURN u AS uid, labels(n) AS labels",
                    uids=uids,
                )
            }
            revs = {
                r["p"]: r["rev"] for r in s.run("MATCH (r:Run) RETURN r.project AS p, r.rev AS rev")
            }
    return nodes, revs


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("run", help="results run directory (records.jsonl)")
    ap.add_argument("--job", help="default: provenance.job of the records")
    ap.add_argument("--no-graph", action="store_true", help="schema check only")
    ap.add_argument("--strict", action="store_true", help="exit 1 if any record is rejected")
    a = ap.parse_args(argv)
    run = Path(a.run).expanduser()
    records = read_records(run)
    if not records:
        sys.exit(f"{run}: no records")
    job = a.job or (records[0].get("provenance") or {}).get("job")
    if not job:
        sys.exit("no job: pass --job")
    check = schema_problems(schema_for(job))
    nodes, revs = (None, None) if a.no_graph else _graph([r.get("uid", "") for r in records])
    rows = gate(records, check, nodes, revs)
    with (run / "gate.jsonl").open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row) + "\n")
    counts = Counter(r["status"] for r in rows)
    print(
        f"{run.name}: {len(rows)} records, "
        + ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
    )
    for row in [r for r in rows if r["status"] == "rejected"][:10]:
        print(f"  rejected {row['uid'][:80]}: {'; '.join(row['reasons'])[:160]}")
    return 1 if a.strict and counts["rejected"] else 0


if __name__ == "__main__":
    sys.exit(main())
