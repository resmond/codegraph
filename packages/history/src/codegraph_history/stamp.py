"""Write ``since`` and ``since_day`` on the live facts whose beginning the ledger knows.

``since``      the commit (short hash) that began the fact, or ``<old>..<new>`` when several
               commits between two runs touch its file: one of those
``since_day``  that commit's date, or the newest candidate's: the fact was there by then

A load replaces the facts, so this runs again after every load.
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from codegraph_store.neo4j_load import REL_SPECS
from neo4j import Driver

from .compare import Fact, Snapshot, described
from .ledger import Entry

PROPS = ("since", "since_day")


def stamps(begun: dict[Fact, Entry], snap: Snapshot, root: Path) -> dict[str, list[dict]]:
    """kind -> rows to write: the fact's key in the graph, ``since`` and ``since_day``."""
    told = described(root, (sha for x in begun.values() for sha in x.event.commits))
    rows: dict[str, list[dict]] = defaultdict(list)
    for fact, x in begun.items():
        key = snap.facts.get(fact)
        if key is None:  # several facts share the stable key: which one began is not known
            continue
        shas = x.event.commits
        since = (
            told[shas[0]][0]
            if len(shas) == 1
            else f"{x.before.info.rev[:10]}..{x.after.info.rev[:10]}"
        )
        rows[fact[0]].append(
            {"a": key[0], "b": key[1], "since": since, "since_day": told[shas[0]][1]}
        )
    return rows


def write(driver: Driver, db: str, project: str, run: str, rows: dict[str, list[dict]]) -> dict:
    """Replace the project's dates in one transaction. Refuses when another run is loaded."""
    counts: dict[str, int] = {}
    with driver.session(database=db) as s, s.begin_transaction() as tx:
        loaded = [
            r["id"] for r in tx.run("MATCH (r:Run {project: $p}) RETURN r.id AS id", p=project)
        ]
        if loaded != [run]:
            raise RuntimeError(f"{project}: {run} is not the loaded run ({loaded}); not dated")
        tx.run(
            "MATCH (n {project: $p}) WHERE n.since IS NOT NULL REMOVE n.since, n.since_day",
            p=project,
        ).consume()
        tx.run(
            "MATCH (n {project: $p})-[r]->() WHERE r.since IS NOT NULL REMOVE r.since, r.since_day",
            p=project,
        ).consume()
        for kind, some in sorted(rows.items()):
            some = [r | {"a": f"{project}:{r['a']}", "b": f"{project}:{r['b']}"} for r in some]
            if kind in REL_SPECS:
                rtype, a, b = REL_SPECS[kind]
                if "{la}" in a:  # Python ids span labels; the uid is unique within each
                    ends = "PyModule|PyClass|PyFunc|PyField|PyExternal"
                    a, b = f"(a:{ends} {{uid: r.a}})", f"(b:{ends} {{uid: r.b}})"
                query = f"UNWIND $rows AS r MATCH {a} MATCH {b} MATCH (a)-[x:{rtype}]->(b) "
            else:
                label = kind if kind.startswith("Py") or kind == "File" else f"Symbol&{kind}"
                query = f"UNWIND $rows AS r MATCH (x:{label} {{uid: r.a}}) "
            n = tx.run(
                query + "SET x.since = r.since, x.since_day = r.since_day RETURN count(x) AS n",
                rows=some,
            ).single()["n"]
            if n != len(some):
                raise RuntimeError(f"rolled back: {kind}: {n} of {len(some)} facts found")
            counts[kind] = n
        tx.commit()
    return counts
