"""cg-propose: draft refactor proposals for one module as annotation files (never edits source).

  uv run cg-propose missing-override --module Mod/Surface [--dry-run]

Reads FreeCAD source text at the facts' line ranges, so the checkout must be clean and at the
loaded run's revision ($FREECAD_SRC, default ~/src/FreeCAD). Existing proposals are never
overwritten once a human has touched them. Then: `cg-annotations load` (or
`cg-load --annotations`) to overlay them, `cg-annotations report` to review.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from datetime import date
from pathlib import Path

from codegraph_annotations.model import write_new_or_refresh
from codegraph_annotations.overlay import DEFAULT_ROOT
from codegraph_freecad_types.scan_io import (
    DEFAULT_SOURCE,
    RevisionMismatch,
    check_revision,
    source_reader,
)
from codegraph_store import settings
from neo4j import READ_ACCESS, GraphDatabase

from .missing_override import KIND, Candidate, apply_class_rule, judge

QUERY = """
MATCH (f:Function {project: 'freecad'})-[:OVERRIDES]->(b:Symbol)
WHERE f.file STARTS WITH $prefix OR any(l IN coalesce(f.locs, []) WHERE l STARTS WITH $prefix)
WITH f, collect(b)[0] AS b
RETURN f.usr AS usr, f.qname AS qname, f.kind AS kind, f.file AS file, f.line AS line,
       coalesce(f.locs, []) AS locs, coalesce(b.qname, b.name) AS base, b.file AS base_file
ORDER BY qname
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="cg-propose", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("kind", choices=[KIND])
    ap.add_argument("--module", required=True, help="codegraph module, e.g. Mod/Surface")
    ap.add_argument("--source", default=DEFAULT_SOURCE)
    ap.add_argument("--out", default=str(DEFAULT_ROOT / "proposals"))
    ap.add_argument("--dry-run", action="store_true", help="judge and count; write no files")
    settings.add_arguments(ap)
    a = ap.parse_args(argv)

    source = Path(a.source).expanduser()
    prefix = f"src/{a.module}/"
    conn = settings.resolve(a.uri, a.database)
    with GraphDatabase.driver(conn.uri, auth=conn.credentials()) as driver:
        try:
            run = check_revision(driver, conn.database, source)
        except RevisionMismatch as e:
            sys.exit(f"cg-propose: {e}")
        with driver.session(database=conn.database, default_access_mode=READ_ACCESS) as s:
            rows = s.run(QUERY, prefix=prefix).data()
    read = source_reader(source)
    verdicts: Counter[str] = Counter()
    actions: Counter[str] = Counter()
    judged = []
    for r in rows:
        c = Candidate(
            r["usr"],
            r["qname"],
            r["kind"],
            r["file"],
            r["line"],
            tuple(r["locs"]),
            r["base"],
            r["base_file"],
        )
        judged.append((c, *judge(c, read, prefix)))
    for _c, verdict, data in apply_class_rule(judged, read, prefix):
        verdicts[verdict] += 1
        if data and not a.dry_run:
            data["created"] = {"freecad_rev": run, "on": date.today().isoformat()}
            actions[write_new_or_refresh(Path(a.out), data)] += 1
    print(f"{a.module} at {run}: {len(rows)} overriding methods")
    for k, v in verdicts.most_common():
        print(f"  {k:18} {v}")
    if actions:
        print("files: " + ", ".join(f"{k} {v}" for k, v in actions.most_common()) + f" -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
