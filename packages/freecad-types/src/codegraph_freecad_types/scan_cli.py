"""cg-scan-types: add what clang facts cannot show to the lifted FreeCAD types.

Run after cg-lift-types (or use cg-load --lift-types --scan-types). Reads FreeCAD source text,
so the checkout must be clean and at the loaded run's revision (else it refuses; --force
overrides). Same connection defaults as cg-load.

  uv run cg-scan-types [--source ~/src/FreeCAD] [--dry-run] [--force]
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from codegraph_store import settings
from codegraph_store.lock import writer
from neo4j import GraphDatabase

from .scan import build_scan
from .scan_io import (
    RevisionMismatch,
    check_revision,
    default_source,
    read_inputs,
    source_reader,
    write_scan,
)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="cg-scan-types",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--source", default=None, help="FreeCAD checkout ($FREECAD_SRC)")
    settings.add_arguments(ap)
    ap.add_argument("--dry-run", action="store_true", help="scan and print counts; write nothing")
    ap.add_argument("--force", action="store_true", help="skip the checkout revision check")
    a = ap.parse_args(argv)

    source = Path(a.source or default_source()).expanduser()
    conn = settings.resolve(a.uri, a.database)
    a.database = conn.database
    t = time.time()
    with GraphDatabase.driver(conn.uri, auth=conn.credentials()) as driver:
        try:
            rev = check_revision(driver, a.database, source, a.force)
        except RevisionMismatch as e:
            sys.exit(f"cg-scan-types: {e}")
        g, cpp_files = read_inputs(driver, a.database)
        result = build_scan(g, source_reader(source), cpp_files)
        print(
            f"scanned {source} at {rev}: {len(cpp_files)} C++ files, "
            f"{len(g.pymodule_files)} Python modules ({time.time() - t:.0f} s)"
        )
        for k, v in result.counts().items():
            print(f"  {k:24} {v}")
        for k, v in sorted(result.unmatched.items()):
            print(f"  unmatched: {k:40} {v}")
        for name, sites in sorted(result.unknown_types.items()):
            print(f"  not an object type: {name:32} {len(sites):3}  {sites[0]}")
        for name, site in sorted(result.outside, key=lambda x: x[1]):
            print(f"  outside any function: {name:30} {site}")
        if a.dry_run:
            print("dry run: nothing written")
            return 0
        with writer(driver, a.database, "cg-scan-types"):
            written = write_scan(driver, a.database, result)
    print(f"written ({time.time() - t:.0f} s): {written}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
