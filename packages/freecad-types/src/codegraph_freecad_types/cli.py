"""cg-lift-types: lift FreeCAD types from the loaded facts into the same Neo4j.

Run after every cg-load. Same connection defaults and password handling as cg-load.

  uv run cg-lift-types [--dry-run] [--uri bolt://...] [--auth-env host:/path/.env]
"""

from __future__ import annotations

import argparse
import sys
import time

from codegraph_store.cli import DEFAULT_ENV, DEFAULT_URI, _password
from neo4j import GraphDatabase

from .lift import build_lift
from .neo4j_io import read_facts, write_lift


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="cg-lift-types",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--uri", default=DEFAULT_URI)
    ap.add_argument("--auth-env", default=DEFAULT_ENV, help="host:path of the NEO4J_AUTH .env")
    ap.add_argument("--database", default="neo4j")
    ap.add_argument("--dry-run", action="store_true", help="read and compute only; write nothing")
    a = ap.parse_args(argv)

    user, pw = _password(a.auth_env)
    t = time.time()
    with GraphDatabase.driver(a.uri, auth=(user, pw)) as driver:
        classes, inherits, fields = read_facts(driver, a.database)
        lift = build_lift(classes, inherits, fields)
        print(
            f"read {len(classes)} classes, {len(inherits)} inherits, {len(fields)} fields "
            f"({time.time() - t:.0f} s)"
        )
        for k, v in lift.counts().items():
            print(f"  {k:20} {v}")
        print(f"  {'unresolved property-like fields':20} {lift.unresolved_property_fields}")
        if a.dry_run:
            print("dry run: nothing written")
            return 0
        written = write_lift(driver, a.database, lift)
    print(f"written ({time.time() - t:.0f} s): {written}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
