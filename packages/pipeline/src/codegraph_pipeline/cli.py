"""cg-pipeline: the decisions behind scripts/pipeline.sh (which calls it; not used directly).

cg-pipeline on HOST -- ARGS...     run scripts/pipeline.sh ARGS on HOST
cg-pipeline try-check [--dry-run]  exit 1 unless the database of $NEO4J_URI may be used for a try
cg-pipeline try-prune DIR          delete the run folders of older tries
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

import neo4j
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
    return Remote(a.host, str(theirs)).start(run, repo)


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
