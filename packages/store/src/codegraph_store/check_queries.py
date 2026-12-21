"""Run every query in queries/**/*.cypher against Neo4j and report rows and time.

    uv run cg-check-queries [--dir queries] [--timeout 120]

A query fails on an error or when it returns no rows (its example values on the first WITH line
no longer match the graph). Without `--dir` it also runs the examples of the questions made of
several steps (`questions/in-steps/`, steps.py). Exit 1 if any query or question fails.
Read-only: queries run in read transactions, so a query that tries to write is rejected by the
database.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from neo4j import READ_ACCESS, GraphDatabase, Query

from . import settings, steps


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--dir", help="only the queries under this folder")
    settings.add_arguments(ap, "--db")
    ap.add_argument("--timeout", type=float, default=120, help="seconds per query")
    a = ap.parse_args(argv)

    folder = Path(a.dir) if a.dir else Path(__file__).resolve().parents[4] / "queries"
    files = sorted(folder.rglob("*.cypher"))
    if not files:
        sys.exit(f"no .cypher files under {folder}")
    questions = [] if a.dir else steps.read()
    failed = wrong = 0
    conn = settings.resolve(a.uri, a.database)
    with GraphDatabase.driver(conn.uri, auth=conn.credentials()) as driver:
        with driver.session(database=conn.database, default_access_mode=READ_ACCESS) as s:
            for f in files:
                text = f.read_text()
                title = text.splitlines()[0].lstrip("/ ").strip()
                t = time.time()
                try:
                    rows = s.run(Query(text, timeout=a.timeout)).data()
                    status = "ok  " if rows else "EMPTY"
                    failed += not rows
                    detail = f"{len(rows):>4} rows"
                except Exception as exc:  # report and continue
                    status, detail = "ERR ", f"{type(exc).__name__}: {str(exc)[:120]}"
                    failed += 1
                el = time.time() - t
                print(f"{status} {el:6.1f}s  {f.relative_to(folder)}  {detail}  ({title})")
            for q in questions:
                t = time.time()
                ok, detail = steps.check(q, s, a.timeout)
                wrong += not ok
                word = "ok  " if ok else "ERR "
                print(f"{word} {time.time() - t:6.1f}s  in-steps/{q.id}  {detail}")
    print(f"{len(files) - failed}/{len(files)} queries ok")
    if questions:
        print(f"{len(questions) - wrong}/{len(questions)} questions in steps ok")
    return 1 if failed or wrong else 0


if __name__ == "__main__":
    sys.exit(main())
