"""cg-when: since when does this hold, and what came and went?

  uv run cg-when NAME                  a function, class, field or file: since when, what went
  uv run cg-when NAME OTHER            the links from NAME to OTHER (calls, uses, includes ...)
  uv run cg-when --between REV REV     what came and went between two recorded revisions
                 [--under src/Mod/Part] [--kind CALLS]

NAME is a qualified C++ name (App::Document::recompute), a Python id (Mod.Draft.draftutils.utils)
or a path; the end of one will do. The answer comes from the ledger (cg-history). What is older
than the ledger has no recorded beginning: for that, `git blame` of the line, which tells when
the line was last edited. That is often not when the fact began (right for 68% of the calls in a
check on NodeGraphQt, docs/plans/2026-12-12-revision-time.md), so it is always marked as blame.
Read-only. Exit: 0 something found, 1 nothing, 2 no ledger.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

from codegraph_schema import projects
from codegraph_store import settings
from neo4j import Driver, GraphDatabase

from . import compare as c
from .compare import stable
from .ledger import Entry, Ledger, Run, ledger_path

NODES = "Symbol|File|PyModule|PyClass|PyFunc|PyField"
KIND_OF = {("CALLS", True): "PY_CALLS", ("READS", True): "PY_READS", ("WRITES", True): "PY_WRITES"}


def find(driver: Driver, db: str, project: str, name: str, limit: int = 20) -> list[dict]:
    """Nodes with this name; those that only end with it when none has it whole."""
    query = (
        f"MATCH (n:{NODES} {{project: $p}}) WHERE NOT n:External "
        "WITH n, coalesce(n.qname, n.id, n.path) AS name WHERE TEST "
        "RETURN n.uid AS uid, coalesce(n.usr, n.id, n.path) AS key, name, n.file AS file, "
        "n.line AS line, [l IN labels(n) WHERE l <> 'Symbol'][0] AS kind ORDER BY name LIMIT $n"
    )
    for test in ("name = $q", "any(s IN ['::', '.', '/'] WHERE name ENDS WITH s + $q)"):
        got = driver.execute_query(
            query.replace("TEST", test), p=project, q=name, n=limit, database_=db, routing_="r"
        ).records
        if got:
            return [r.data() for r in got]
    return []


def links(driver: Driver, db: str, a: list[dict], b: list[dict]) -> list[dict]:
    """Links from one of ``a`` to one of ``b``, with the first place they are written at."""
    got = driver.execute_query(
        f"UNWIND $a AS ua MATCH (a:{NODES} {{uid: ua}}) UNWIND $b AS ub "
        f"MATCH (b:{NODES} {{uid: ub}}) MATCH (a)-[r]->(b) "
        "RETURN a.uid AS a, b.uid AS b, type(r) AS kind, r.sites AS sites, r.lines AS lines",
        a=[x["uid"] for x in a], b=[x["uid"] for x in b], database_=db, routing_="r",
    ).records  # fmt: skip
    nodes = {x["uid"]: x for x in (*a, *b)}
    out = []
    for r in got:
        x, y = nodes[r["a"]], nodes[r["b"]]
        kind = KIND_OF.get((r["kind"], x["kind"].startswith("Py")), r["kind"])
        if kind not in c.LINKS:
            continue
        path, line = x["file"], None
        if r["sites"]:
            path, line = min(
                (s.rsplit(":", 2)[:2] for s in r["sites"]), key=lambda s: (s[0], int(s[1]))
            )
        elif r["lines"]:
            line = min(r["lines"])
        out.append({"kind": kind, "a": x, "b": y, "file": path, "line": line and int(line)})
    return out


def blame(root: Path, rev: str, path: str | None, line: int | None) -> str:
    """'<hash> <date> <subject>' of the commit that last edited the line, or ''."""
    if not path or not line:
        return ""
    try:
        out = c.git(
            root, "blame", "-w", "-l", "-s", f"-L{line},{line}", rev, "--", path
        )  # fmt: skip
    except subprocess.CalledProcessError:
        return ""
    sha = out.split()[0].lstrip("^")
    return " ".join(c.described(root, [sha]).get(sha, ("", "", ""))).strip()


def span(x: Entry) -> str:
    return f"{x.before.info.rev[:10]} ({x.before.day}) and {x.after.info.rev[:10]} ({x.after.day})"


def reasons(x: Entry, told: dict[str, tuple[str, str, str]]) -> str:
    e = x.event
    if e.reason == "rules":
        return f"between {span(x)}, because the extractor changed: nothing known about the code"
    if e.reason == "unexplained":
        return f"between {span(x)}; no commit between them touches its file"
    lines = [f"{day} {short} {subject}" for short, day, subject in (told[s] for s in e.commits[:8])]
    if len(e.commits) == 1:
        return lines[0]
    more = f"\n      and {len(e.commits) - 8} more" if len(e.commits) > 8 else ""
    return f"in one of {len(e.commits)} commits between {span(x)}:\n      " + (
        "\n      ".join(lines) + more
    )


def since(
    fact: c.Fact, live: bool, ledger: Ledger, runs: list[Run], root: Path, at: tuple
) -> list[str]:
    """What is known of one fact, as lines to print."""
    entries = list(ledger.entries("kind = ? AND a = ? AND b = ?", fact))
    told = c.described(root, (s for x in entries for s in x.event.commits))
    first = ledger.first_run(fact[0])
    out = []
    if not entries or not entries[0].event.came:
        started = runs[(first or 1) - 1]
        line = f"there on {started.day}, when the record of {fact[0]} begins"
        by = blame(root, runs[-1].info.rev, *at) if live else ""
        out.append(line + (f"; blame, its line last edited: {by}" if by else ""))
    for x in entries:
        out.append(("came " if x.event.came else "went ") + reasons(x, told))
    return out


def show_between(a, ledger: Ledger, runs: list[Run], root: Path) -> int:
    lo, hi = (
        next((r.n for r in runs if r.info.rev.startswith(rev) or r.info.name == rev), None)
        for rev in a.between
    )
    if lo is None or hi is None or lo >= hi:
        print("not two recorded revisions, older first; see cg-history show --project", a.project)
        return 1
    where, args = "run > ? AND run <= ? AND substr(file, 1, ?) = ?", [lo, hi, len(a.under), a.under]
    if a.kind:
        where, args = where + " AND kind = ?", [*args, a.kind]
    net: dict[c.Fact, Entry | None] = {}
    for x in ledger.entries(where, tuple(args)):  # came and went again in between: no difference
        f = x.event.fact
        net[f] = None if net.get(f) and net[f].event.came != x.event.came else x
    left = [x for x in net.values() if x]
    if not left:
        print("nothing came or went")
        return 1
    print_list(left[: a.limit], root)
    if len(left) > a.limit:
        print(f"... {len(left) - a.limit:,} more (--limit)")
    return 0


def print_list(entries: Iterable[Entry], root: Path) -> None:
    entries = list(entries)
    told = c.described(root, (s for x in entries for s in x.event.commits))
    for x in entries:
        e = x.event
        to = f" -> {e.name_b}" if e.name_b else ""
        by = told[e.commits[0]][0] if len(e.commits) == 1 else f"{len(e.commits)} commits"
        by = by if e.reason == "code" else e.reason
        print(f"{'+' if e.came else '-'} {e.fact[0]:<10} {e.name_a}{to}  [{by}] {e.file}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="cg-when", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("name", nargs="*", help="NAME, or NAME OTHER")
    ap.add_argument("--project", default=projects.DEFAULT_PROJECT)
    ap.add_argument("--between", nargs=2, metavar="REV")
    ap.add_argument("--under", default="", help="only facts written in files under this path")
    ap.add_argument("--kind", help="only this kind: CALLS, PY_CALLS, Function ...")
    ap.add_argument("--limit", type=int, default=40)
    settings.add_arguments(ap)
    a = ap.parse_args(argv)
    if bool(a.between) == bool(a.name) or len(a.name) > 2:
        ap.error("give NAME, NAME OTHER, or --between REV REV")
    path = ledger_path(a.project)
    if not path.exists():
        print(f"no ledger for {a.project} ({path}): cg-history add")
        return 2
    ledger, root = Ledger(path), projects.load_project(a.project).root
    runs = ledger.runs()
    if a.between:
        return show_between(a, ledger, runs, root)

    conn = settings.resolve(a.uri, a.database)
    with GraphDatabase.driver(conn.uri, auth=conn.credentials()) as driver:
        ends = [find(driver, conn.database, a.project, n) for n in a.name]
        rows = links(driver, conn.database, *ends) if len(ends) == 2 and all(ends) else []
    found = False
    if len(ends) == 1:
        for n in ends[0]:
            found = True
            print(f"{n['kind']} {n['name']}")
            at = (n["file"], n["line"])
            fact = (n["kind"], stable(n["key"]), "")
            for line in since(fact, True, ledger, runs, root, at):
                print("   " + line)
    for r in rows:
        found = True
        print(f"{r['kind']} {r['a']['name']} -> {r['b']['name']}")
        fact = (r["kind"], stable(r["a"]["key"]), stable(r["b"]["key"]))
        for line in since(fact, True, ledger, runs, root, (r["file"], r["line"])):
            print("   " + line)

    # what is no longer there: by the name it had
    def named(column: str, name: str) -> tuple[str, list[str]]:
        ends = [s + name for s in ("::", ".", "/")]
        test = " OR ".join(f"substr({column}, -{len(e)}) = ?" for e in ends)
        return f"({column} = ? OR {test})", [name, *ends]

    where, args = named("name_a", a.name[0])
    if len(a.name) == 2:
        other, more = named("name_b", a.name[1])
        where, args = f"{where} AND {other}", args + more
    last: dict[c.Fact, Entry] = {}
    for x in ledger.entries(where, tuple(args)):
        last[x.event.fact] = x
    gone = [x for x in last.values() if not x.event.came]
    if gone:
        found = True
        print(f"no longer there ({len(gone)}):")
        print_list(gone[: a.limit], root)
    if not found:
        print(f"nothing named {' -> '.join(a.name)} in {a.project}, now or in the ledger")
    return 0 if found else 1


if __name__ == "__main__":
    sys.exit(main())
