"""cg-structure: who is used, and who belongs together, from a project's loaded facts.

Reads the links between files from Neo4j and writes back, on every source file, ``unit``,
``users``, ``users_outside``, ``unit_lines`` and ``cluster``, and one ``:Cluster`` per group
(docs/schema-guide.md). Run after a load, which deletes them; the night run does, for FreeCAD.

  uv run cg-structure [--project freecad] [--dry-run]
"""

from __future__ import annotations

import argparse
import sys
import time

from codegraph_store import settings
from codegraph_store.lock import writer
from neo4j import GraphDatabase

from .neo4j_io import read_facts, write
from .rules import Structure, rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="cg-structure",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--project", default="freecad")
    settings.add_arguments(ap)
    ap.add_argument("--dry-run", action="store_true", help="compute and print; write nothing")
    a = ap.parse_args(argv)
    conn = settings.resolve(a.uri, a.database)
    t = time.time()
    with GraphDatabase.driver(conn.uri, auth=conn.credentials()) as driver:
        s = Structure.of(read_facts(driver, conn.database, a.project))
        if not s.units:
            print(f"{a.project}: no source files under src/ are loaded; nothing written")
            return 1
        print(f"{a.project}: {len(s.units):,} units, {len(s.links):,} links between them")
        files, clusters = rows(s, a.project)
        stable = {c["module"]: c["stability"] for c in clusters}
        print("stability: " + ", ".join(f"{m} {v:.2f}" for m, v in sorted(stable.items())))
        if a.dry_run:
            print(f"dry run: {len(files):,} files and {len(clusters):,} clusters not written")
            return 0
        with writer(driver, conn.database, f"cg-structure {a.project}"):
            written = write(driver, conn.database, a.project, files, clusters)
        for k, v in written.items():
            print(f"  {k:<22} {v:>9,}")
    print(f"structure written in {time.time() - t:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
