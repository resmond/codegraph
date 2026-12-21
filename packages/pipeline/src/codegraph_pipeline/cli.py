"""cg-pipeline: the decisions behind scripts/pipeline.sh (which calls it; not used directly).

cg-pipeline on HOST -- ARGS...     run scripts/pipeline.sh ARGS on HOST
cg-pipeline try-check [--dry-run]  exit 1 unless the database of $NEO4J_URI may be used for a try
cg-pipeline try-prune DIR          delete the run folders of older tries
cg-pipeline loaded                 "<project> <run>" for what the database holds
cg-pipeline run-folder DIR         the folder to use when DIR is to be parsed again today
cg-pipeline dates [--from HOST]    date the loaded facts (cg-history) from the ledgers here
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

import neo4j
from codegraph_history.ledger import ledger_path
from codegraph_schema import streams
from codegraph_store import settings

from . import rules
from .remote import Remote, main_checkout


def _on(a: argparse.Namespace) -> int:
    repo = Path.cwd()
    home = Path.home()
    args = a.args[1:] if a.args[:1] == ["--"] else a.args
    run = rules.remote_run(a.host, args)
    # the other machine's checkout: where the main one is here, unless told otherwise
    theirs = Path(os.environ.get("PIPELINE_REMOTE_REPO") or main_checkout(repo))
    if theirs.is_relative_to(home):
        theirs = theirs.relative_to(home)
    there = Remote(a.host, str(theirs))
    rc = there.start(run, repo)
    if run.loads and there.loaded and os.environ.get("NIGHTLY_HISTORY", "yes") == "yes":
        print("== the history is kept here: dating the new facts", flush=True)
        return _date(a.host, there.loaded) or rc
    if run.loads and run.background and not run.follow:
        print(f"when it has finished: scripts/pipeline.sh dates --from {a.host}")
    return rc


def _run_folder(a: argparse.Namespace) -> int:
    runs = a.dir.parent
    found = runs.iterdir() if runs.is_dir() else ()
    complete = {d.name for d in found if d.is_dir() and not (d / "INCOMPLETE").exists()}
    print(runs / rules.run_name(a.dir.name, complete))
    return 0


def _loaded() -> dict[str, str]:
    s = settings.resolve()
    with neo4j.GraphDatabase.driver(s.uri, auth=s.credentials()) as driver:
        found = driver.execute_query(
            "MATCH (r:Run) RETURN r.project AS p, r.id AS id ORDER BY p", database_=s.database
        ).records
    return {r["p"]: r["id"] for r in found}


def _print_loaded(a: argparse.Namespace) -> int:
    for project, run in _loaded().items():
        print(project, run)
    return 0


def _date(host: str | None, wanted: list[str] | None = None) -> int:
    """Add each loaded run to its ledger and date the facts; fetches a run folder made on HOST.

    Then ask the questions with known answers: the run elsewhere could not, some need the dates.
    """
    runs, bad = streams.state("runs")[0], 0
    for project, run in _loaded().items():
        # asked for nothing in particular: the projects that have a history here
        if not (ledger_path(project).is_file() if wanted is None else project in wanted):
            continue
        if not (runs / run).is_dir():
            if not host:
                print(f"{project}: {run} is not here: add --from HOST", file=sys.stderr)
                bad = 1
                continue
            part = runs / f".fetch-{run}"  # renamed when whole: half a folder is never compared
            src = f"{host}:.cache/codegraph/runs/{run}/"
            if subprocess.run(["rsync", "-a", "--delete", src, f"{part}/"]).returncode:
                print(f"{project}: could not fetch {run} from {host}", file=sys.stderr)
                bad = 1
                continue
            part.rename(runs / run)
        for args in (["add", str(runs / run)], ["stamp", "--project", project]):
            if subprocess.run(["cg-history", *args]).returncode:
                bad = 1
                break
    return bad or subprocess.run(["cg-check-answers"]).returncode


def _dates(a: argparse.Namespace) -> int:
    if a.host:
        rules.remote_run(a.host, ["status"])  # a host name, not an option
    return _date(a.host)


def _try_check(a: argparse.Namespace) -> int:
    s = settings.resolve()
    # what this machine uses without the environment: its main database
    main_uri = settings.configured_uri()
    rules.check_addresses(s.uri, main_uri)
    with neo4j.GraphDatabase.driver(
        s.uri, auth=s.credentials(), notifications_min_severity="OFF"
    ) as driver:
        r = driver.execute_query(
            "RETURN EXISTS { MATCH (t:TryDatabase) } AS marked, COUNT { (r:Run) } AS runs, "
            "COUNT { (x:Annotation) } AS annotations",
            database_=s.database,
        ).records[0]
        mark = rules.check_database(r["marked"], r["runs"], r["annotations"])
        if mark and not a.dry_run:
            driver.execute_query(
                "MERGE (t:TryDatabase {note: 'pipeline.sh try loads here; nothing here is kept'})",
                database_=s.database,
            )
    print(f"try database {s.uri}: {'empty, now marked' if mark else 'marked as one'}")
    return 0


def _try_prune(a: argparse.Namespace) -> int:
    runs = a.dir.expanduser()
    names = [d.name for d in runs.iterdir() if d.is_dir() and not d.is_symlink()]
    for name in rules.old_runs(names, a.keep):
        shutil.rmtree(runs / name)
        print(f"deleted older try run {name}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="cg-pipeline", description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("on")
    p.add_argument("host")
    p.add_argument("args", nargs=argparse.REMAINDER)
    p.set_defaults(run=_on)
    p = sub.add_parser("try-check")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(run=_try_check)
    p = sub.add_parser("try-prune")
    p.add_argument("dir", type=Path)
    p.add_argument("--keep", type=int, default=2)
    p.set_defaults(run=_try_prune)
    p = sub.add_parser("run-folder")
    p.add_argument("dir", type=Path)
    p.set_defaults(run=_run_folder)
    sub.add_parser("loaded").set_defaults(run=_print_loaded)
    p = sub.add_parser("dates")
    p.add_argument("--from", dest="host")
    p.set_defaults(run=_dates)
    a = ap.parse_args(argv)
    try:
        return a.run(a)
    except rules.Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
