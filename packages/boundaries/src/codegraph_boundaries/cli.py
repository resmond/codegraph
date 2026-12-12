"""cg-lift-boundaries: rebuild the boundary layer (docs/boundaries.md) from the loaded runs.

Reads the run directories of the runs loaded in Neo4j (or the --run directories given), the
binding stubs at each run's revision (git show), and replaces every :Boundary and :Endpoint
with its links. Run after the loads (the night run does).

  uv run cg-lift-boundaries [--dry-run]
  uv run cg-lift-boundaries --run ~/.cache/codegraph/runs/<run> --dry-run   # no database
"""

from __future__ import annotations

import argparse
import sys
import time
from collections import Counter
from pathlib import Path

from codegraph_store import settings
from codegraph_store.lock import writer
from neo4j import GraphDatabase

from . import io


def report(lifts) -> None:
    for project, lift in lifts.items():
        kinds = Counter(e.kind for e in lift.endpoints.values())
        rels = Counter(f"{lk.rel} from {lk.src_label}" for lk in lift.links)
        print(f"{project}: {len(lift.endpoints)} endpoints {dict(kinds)}")
        for k, v in sorted(rels.items()):
            print(f"  {k:28} {v}")
        for k, v in sorted(lift.notes.items()):
            print(f"  note {k:23} {v}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="cg-lift-boundaries",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--run", action="append", default=[], help="run directory (repeatable)")
    settings.add_arguments(ap)
    ap.add_argument("--dry-run", action="store_true", help="lift and print counts; write nothing")
    a = ap.parse_args(argv)
    t = time.time()
    runs = [Path(r).expanduser() for r in a.run]
    if a.dry_run and runs:
        driver = None
    else:
        conn = settings.resolve(a.uri, a.database)
        a.database = conn.database
        driver = GraphDatabase.driver(conn.uri, auth=conn.credentials())
    try:
        if not runs:
            runs = io.loaded_runs(driver, a.database)
        wanted = {p for b in io.boundary_records() for p in b["projects"]}
        runs = [r for r in runs if io.run_project(r) in wanted]  # read only what is lifted
        facts = [io.read_run(r) for r in runs]
        texts = {f.project: io.texts_at(f.project, f.rev) for f in facts}
        lifts = io.build(facts, texts)
        print(f"lifted {len(runs)} runs in {time.time() - t:.0f} s")
        report(lifts)
        if a.dry_run:
            print("dry run: nothing written")
            return 0
        with writer(driver, a.database, "cg-lift-boundaries"):
            written = io.write(driver, a.database, lifts)
        print(f"written ({time.time() - t:.0f} s):")
        for k, v in written.items():
            print(f"  {k:36} {v}")
    finally:
        if driver is not None:
            driver.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
