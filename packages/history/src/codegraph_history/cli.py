"""cg-history: keep what came and went between a project's runs.

  uv run cg-history add RUN [RUN ...]    compare each run (oldest first) with the one before it
  uv run cg-history stamp --project P    write `since` on the loaded facts that have a date
  uv run cg-history show --project P     the runs in the ledger

RUN is a folder, or a name under ~/.cache/codegraph/runs. Comparing needs the folder of the
ledger's last run too: keep it until the next one is added. A run whose records do not say which
rules made it (before 2026-12-12) counts as made by "schema <version>"; with --todays-rules, as
made by the extractors as they are now. Stamp after a load, with the same run in the ledger.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from functools import cache
from pathlib import Path

from codegraph_schema import projects
from codegraph_store import settings
from codegraph_store.lock import writer
from codegraph_store.model import build_graph, run_project

from . import compare as c
from . import stamp as st
from .ledger import Ledger, ledger_path

RUNS = Path("~/.cache/codegraph/runs")


def folder(name: str) -> Path:
    p = Path(name).expanduser()
    return p.resolve() if p.is_dir() else RUNS.expanduser() / name


def _records(run: Path) -> dict[str, dict]:
    """tool -> its last run record"""
    out = {}
    if (run / "runs.jsonl").exists():
        for line in (run / "runs.jsonl").read_text(encoding="utf-8").splitlines():
            if line.strip():
                out["extract-cpp"] = json.loads(line)
    if (run / "python.jsonl").exists():
        with (run / "python.jsonl").open(encoding="utf-8") as fh:
            out["extract-py"] = json.loads(fh.readline())
    return out


@cache  # libclang can be set up only once
def todays_rules(name: str) -> dict[str, str]:
    from codegraph_schema.rules import rules_of

    project = projects.load_project(name)
    out = {"extract-py": rules_of("codegraph_extract_py", project)}
    if project.cpp:
        from codegraph_extract_cpp.toolchain import Toolchain

        tc = Toolchain.for_project(project.name)
        out["extract-cpp"] = rules_of(
            "codegraph_extract_cpp", project, tc.version(), tc.check_versions()[0]
        )
    return out


def info_of(run: Path, project: projects.Project, todays: bool) -> c.RunInfo:
    records = _records(run)
    if not records:
        sys.exit(f"{run}: no run record")
    now = todays_rules(project.name) if todays else {}
    rules = [
        (r.get("rules") or now.get(tool) or f"schema {r['schema']}")
        if (r := records.get(tool))
        else ""
        for tool in ("extract-cpp", "extract-py")
    ]
    rev = next(r.get("rev") or r["freecad_rev"] for r in records.values())  # before schema 0.4
    return c.RunInfo(run.name, c.commit_of(project.root, rev), (rules[0], rules[1]))


def snapshot(run: Path, project: str, info: c.RunInfo) -> c.Snapshot:
    if (run / "INCOMPLETE").exists():
        sys.exit(f"{run}: the extraction did not finish")
    return c.Snapshot.of(build_graph(run, project, flow=False), info)


def add(a: argparse.Namespace) -> int:
    runs = [folder(r) for r in a.runs]
    missing = [r for r in runs if not r.is_dir()]
    if missing:
        sys.exit(f"no such run: {missing[0]}")
    found = {run_project(r) for r in runs}
    if len(found) != 1:
        sys.exit(f"runs of several projects: {sorted(found)}")
    name = found.pop()
    project, ledger = projects.load_project(name), Ledger(ledger_path(name))
    known, before = ledger.runs(), None
    for run in runs:
        if run.name in {r.info.name for r in known}:
            print(f"{run.name}: already in the ledger")
            continue
        t = time.time()
        info = info_of(run, project, a.todays_rules)
        if known and c.is_older(project.root, info.rev, known[-1].info.rev):
            print(f"{run.name}: older than the ledger's last run; not added")
            continue
        if known and before is None:
            last = known[-1].info
            if folder(last.name).is_dir():
                before = snapshot(folder(last.name), name, last)
            else:
                print(f"the folder of {last.name} is gone: {run.name} starts again without it")
        now = snapshot(run, name, info)
        events = None
        if before:
            between = c.commits_between(project.root, before.info.rev, now.info.rev)
            events = c.compare(before, now, between)
        day = c.git(project.root, "log", "-1", "--format=%cs", now.info.rev).strip()
        ledger.add(now.info, day, len(now.facts), now.kinds, events)
        known, before = ledger.runs(), now
        n = Counter((e.reason, "came" if e.came else "went") for e in events or ())
        told = ", ".join(f"{r} {w} {v:,}" for (r, w), v in sorted(n.items())) or "no change"
        told = told if events is not None else "first run, nothing to compare"
        print(f"{run.name}: {len(now.facts):,} facts; {told} ({time.time() - t:.0f} s)")
    return 0


def stamp(a: argparse.Namespace) -> int:
    from neo4j import GraphDatabase

    project, ledger = projects.load_project(a.project), Ledger(ledger_path(a.project))
    runs = ledger.runs()
    if not runs:
        sys.exit(f"{a.project}: no ledger yet (cg-history add)")
    last = runs[-1].info
    snap = snapshot(folder(last.name), a.project, last)
    rows = st.stamps(ledger.begun(), snap, project.root)
    conn = settings.resolve(a.uri, a.database)
    with GraphDatabase.driver(conn.uri, auth=conn.credentials()) as driver:
        with writer(driver, conn.database, f"cg-history stamp {a.project}"):
            counts = st.write(driver, conn.database, a.project, last.name, rows)
    print(f"{a.project}: {sum(counts.values()):,} facts dated: {counts}")
    return 0


def show(a: argparse.Namespace) -> int:
    ledger = Ledger(ledger_path(a.project))
    came = dict(ledger.db.execute("SELECT run, sum(came) FROM event GROUP BY run"))
    went = dict(ledger.db.execute("SELECT run, sum(1 - came) FROM event GROUP BY run"))
    for r in ledger.runs():
        print(
            f"{r.day}  {r.info.rev[:10]}  +{came.get(r.n, 0):<6,} -{went.get(r.n, 0):<6,} "
            f"{r.info.name}"
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="cg-history", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="do", required=True)
    p = sub.add_parser("add", help="compare runs with the ones before them")
    p.add_argument("runs", nargs="+")
    p.add_argument("--todays-rules", action="store_true")
    p.set_defaults(go=add)
    p = sub.add_parser("stamp", help="write `since` on the loaded facts")
    p.add_argument("--project", default=projects.DEFAULT_PROJECT)
    settings.add_arguments(p)
    p.set_defaults(go=stamp)
    p = sub.add_parser("show", help="the runs in the ledger")
    p.add_argument("--project", default=projects.DEFAULT_PROJECT)
    p.set_defaults(go=show)
    a = ap.parse_args(argv)
    return a.go(a)


if __name__ == "__main__":
    sys.exit(main())
