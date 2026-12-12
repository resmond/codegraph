"""cg-annotations: load the annotation overlay, or report proposals for review.

  uv run cg-annotations load              replace the overlay in Neo4j (also cg-load --annotations)
  uv run cg-annotations report [--status proposed] [--proposal missing-override]

Review = edit ``status`` (accepted / rejected / ...), ``reviewer`` and ``review_note`` in the
proposal's YAML file and commit it; the git diff is the review record.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

from .model import STATUSES, read_all
from .overlay import DEFAULT_ROOT, load_overlay


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="cg-annotations",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("command", choices=["load", "report"])
    ap.add_argument("--root", default=str(DEFAULT_ROOT), help="annotations directory")
    ap.add_argument("--status", choices=STATUSES)
    ap.add_argument("--proposal", help="only this proposal kind, e.g. missing-override")
    a = ap.parse_args(argv)
    root = Path(a.root)

    if a.command == "load":
        from codegraph_store import settings
        from codegraph_store.lock import writer
        from neo4j import GraphDatabase

        conn = settings.resolve()
        with GraphDatabase.driver(conn.uri, auth=conn.credentials()) as driver:
            with writer(driver, conn.database, "cg-annotations load"):
                print(load_overlay(driver, conn.database, root))
        return 0

    proposals = [x for x in read_all(root) if x.data["kind"] == "refactor-proposal"]
    items = [
        x
        for x in proposals
        if (not a.status or x.data["status"] == a.status)
        and (not a.proposal or x.data["proposal"] == a.proposal)
    ]
    print(
        "status: "
        + ", ".join(
            f"{k} {v}" for k, v in sorted(Counter(x.data["status"] for x in proposals).items())
        )
    )
    print("\n| id | status | symbol | anchor |\n|---|---|---|---|")
    for x in sorted(items, key=lambda x: (x.data["anchor"]["file"], x.data["anchor"]["line"])):
        d = x.data
        where = f"{d['anchor']['file']}:{d['anchor']['line']}"
        print(f"| {d['id']} | {d['status']} | `{d['symbol']}` | {where} |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
