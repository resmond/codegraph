"""Load a fact run into codegraph's Neo4j (replaces that project's facts; other projects,
annotations and cadcam-kg's documentation are kept).

    uv run cg-load --run ~/.cache/codegraph/runs/<run> --dry-run   build + counts, no database
    uv run cg-load --run ~/.cache/codegraph/runs/<run>             replace the project's facts

The project comes from the run's records (runs before schema 0.4 are FreeCAD's); --project
overrides it. --lift-types, --scan-types and --annotations are FreeCAD's.

Password: $NEO4J_PASSWORD if set, else read over SSH from the server's compose .env
(NEO4J_AUTH=neo4j/<password>, created by ~/configs/homelab/scripts/deploy-codegraph.sh).
It is held in memory only and never printed or written.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from importlib.metadata import EntryPoint, entry_points
from pathlib import Path

from .model import build_graph

DEFAULT_URI = "bolt://192.168.1.16:7687"  # amd-speech
DEFAULT_ENV = "amd-speech:/opt/codegraph/.env"


def _password(env_spec: str) -> tuple[str, str]:
    if os.environ.get("NEO4J_PASSWORD"):
        return os.environ.get("NEO4J_USER", "neo4j"), os.environ["NEO4J_PASSWORD"]
    host, path = env_spec.split(":", 1)
    out = subprocess.run(
        ["ssh", "-n", host, f"grep -m1 '^NEO4J_AUTH=' {path}"],
        capture_output=True,
        text=True,
    )
    line = out.stdout.strip()
    if out.returncode or "/" not in line:
        sys.exit(f"could not read NEO4J_AUTH from {env_spec} (ssh exit {out.returncode})")
    user, pw = line.split("=", 1)[1].split("/", 1)
    return user, pw


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--run", required=True, help="run directory with tus/, python.jsonl, git.jsonl")
    ap.add_argument("--uri", default=DEFAULT_URI)
    ap.add_argument("--db", default="neo4j")
    ap.add_argument("--auth-env", default=DEFAULT_ENV, help="host:path of the NEO4J_AUTH .env")
    ap.add_argument("--batch", type=int, default=5000)
    ap.add_argument("--dry-run", action="store_true", help="build the graph, print counts only")
    ap.add_argument("--project", default=None, help="override the run's project")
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
    g = build_graph(Path(a.run), a.project)
    project, rev = g.project.name, g.run["rev"]
    if steps and project != "freecad":
        ap.error(f"--lift-types/--scan-types/--annotations are FreeCAD's, not {project}'s")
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

    from .neo4j_load import load, verify

    user, pw = _password(a.auth_env)
    with GraphDatabase.driver(a.uri, auth=(user, pw)) as driver:
        driver.verify_connectivity()
        print(f"connected to {a.uri}; replacing {project}'s facts (other projects kept)")
        load(driver, g, db=a.db, batch=a.batch)
        got = verify(driver, a.db, project)
        print(f"verify (database, {project}):")
        for k, v in got.items():
            print(f"  {k:<22} {v:>9,}")
        for step in steps:
            print(f"post-load step {step.name}:")
            for k, v in step.load()(driver, a.db).items():
                print(f"  {k:<22} {v:>9,}")
    return 0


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
