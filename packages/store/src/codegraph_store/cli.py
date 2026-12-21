"""Load a fact run into codegraph's Neo4j (replaces that project's facts; other projects,
annotations and any data that does not carry codegraph's labels are kept).

    uv run cg-load --run ~/.cache/codegraph/runs/<run> --dry-run   build + counts, no database
    uv run cg-load --run ~/.cache/codegraph/runs/<run>             replace the project's facts

The project comes from the run's records (runs before schema 0.4 are FreeCAD's); --project
overrides it. --lift-types and --scan-types are FreeCAD's; --annotations (the overlay of all
projects' annotation files) runs after any load. --flow / --no-flow: control flow (schema 0.6).

Connection: --uri, else $NEO4J_URI, else the stream's [neo4j] (docs/streams.md); credentials from
$NEO4J_PASSWORD or an auth command (codegraph_store.settings; `uv run cg-config` shows what is
resolved). They are held in memory only and never printed or written.
"""

from __future__ import annotations

import argparse
import sys
import time
from importlib.metadata import EntryPoint, entry_points
from pathlib import Path

from . import settings
from .model import build_graph


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--run", required=True, help="run directory with tus/, python.jsonl, git.jsonl")
    settings.add_arguments(ap, "--db")
    ap.add_argument("--batch", type=int, default=5000)
    ap.add_argument("--dry-run", action="store_true", help="build the graph, print counts only")
    ap.add_argument("--project", default=None, help="override the run's project")
    ap.add_argument(
        "--flow",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="load control flow (flow.jsonl, schema 0.6); default: the profile's [flow] load",
    )
    ap.add_argument(
        "--lift-types",
        action="store_true",
        help="after loading, run the FreeCAD type lift (cg-lift-types) on the same database",
    )
    ap.add_argument(
        "--scan-types",
        action="store_true",
        help="then add view providers, property docs, workbenches and Python types from the "
        "FreeCAD source (cg-scan-types; checkout must match the run, $FREECAD_SRC)",
    )
    ap.add_argument(
        "--annotations",
        action="store_true",
        help="finally overlay the annotation files (refactor proposals) and re-link them",
    )
    a = ap.parse_args(argv)
    if a.scan_types and not a.lift_types:
        ap.error("--scan-types builds on the lift: use it with --lift-types")
    names = [
        n
        for n, on in (
            ("lift-types", a.lift_types),
            ("scan-types", a.scan_types),
            ("annotations", a.annotations),
        )
        if on
    ]
    steps = [_post_load_step(n) for n in names]

    t = time.time()
    g = build_graph(Path(a.run), a.project, a.flow)
    project, rev = g.project.name, g.run["rev"]
    if (a.lift_types or a.scan_types) and project != "freecad":
        ap.error(f"--lift-types/--scan-types are FreeCAD's, not {project}'s")
    print(f"built graph from {g.run['id']} in {time.time() - t:.0f} s ({project} {rev})")
    counts = g.counts()
    for k, v in counts.items():
        print(f"  {k:<22} {v:>9,}")
    if g.notes:
        print("notes: " + ", ".join(f"{k}={v:,}" for k, v in sorted(g.notes.items())))
    if a.dry_run:
        if steps:
            print("post-load steps are skipped in a dry run (they need the loaded facts)")
        print("Dry run only - database not touched.")
        return 0

    from neo4j import GraphDatabase

    from .lock import writer
    from .neo4j_load import load, verify

    conn = settings.resolve(a.uri, a.database)
    with GraphDatabase.driver(conn.uri, auth=conn.credentials()) as driver:
        driver.verify_connectivity()
        with writer(driver, conn.database, f"cg-load {project}"):
            _load_and_lift(driver, conn, g, a.batch, steps, load, verify)
    return 0


def _load_and_lift(driver, conn, g, batch, steps, load, verify) -> None:
    project = g.project.name
    print(f"connected to {conn.uri}; replacing {project}'s facts (other projects kept)")
    load(driver, g, db=conn.database, batch=batch)
    got = verify(driver, conn.database, project)
    print(f"verify (database, {project}):")
    for k, v in got.items():
        print(f"  {k:<22} {v:>9,}")
    for step in steps:
        print(f"post-load step {step.name}:")
        for k, v in step.load()(driver, conn.database).items():
            print(f"  {k:<22} {v:>9,}")


def _post_load_step(name: str) -> EntryPoint:
    """A step registered by another package under the ``codegraph.post_load`` entry-point group.

    Steps are looked up by name so that store never imports the packages that build on it
    (decision 1: freecad-types depends on store, not the other way round). A step is a
    callable ``(driver, db) -> dict[str, int]`` of counts written.
    """
    found = entry_points(group="codegraph.post_load", name=name)
    if not found:
        sys.exit(f"post-load step {name!r} is not installed (uv sync --all-packages)")
    return next(iter(found))


if __name__ == "__main__":
    sys.exit(main())
