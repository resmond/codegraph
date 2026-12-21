"""cg-findings: run open-source analyzers over a project, keep what they find, put it in the graph.

  uv run cg-findings scan --project P [--tools ruff,clang-tidy] [--out DIR]
                          [--max-files N] [--minutes M] [--jobs J] [--order rotate|hot]
                          [--no-graph]
  uv run cg-findings write --project P [P ...]
  uv run cg-findings show --project P [--file PATH] [--line N] [--state new|unchanged|fixed]
                          [--tool T] [--tag TAG] [--limit N]
  uv run cg-findings scans --project P
  uv run cg-findings areas --project P [P ...] [--top N] [--out FILE]

``scan`` runs each tool the project has files for (ruff: Python; clang-tidy: C++ with a compile
database), writes its SARIF to ``--out`` (default: the night's folder, else the cache), records
the results in the project's ledger (``$CODEGRAPH_FINDINGS``) and, unless ``--no-graph``, writes
the project's ``:Finding`` nodes again. Findings are tied to functions only when the checkout is
at the revision the graph holds (otherwise only to files). ``show`` and ``scans`` read the
ledger: the first probe, for people and agents, without the graph.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from codegraph_schema import streams
from codegraph_schema.projects import Project, load_project

from . import runners, sarif
from .catalogue import tags
from .ledger import Ledger, ledger_path
from .model import LineReader, attach_text, with_fingerprints

TOOLS = ("ruff", "clang-tidy")
FIXED_SHOWN_DAYS = 7


def git(root: Path, *args: str) -> str | None:
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def same_revision(root: Path, loaded: str | None, head: str) -> bool:
    """Is the checkout at the revision the graph's :Run names (a hash, a tag or a describe)?"""
    if not loaded:
        return False
    for ref in (loaded, loaded.rsplit("-g", 1)[-1] if "-g" in loaded else None):
        if ref and git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}") == head:
            return True
    return False


def default_out() -> Path:
    night = os.environ.get("NIGHTLY_OUT")
    base = Path(night) if night else streams.state("work")[0] / "findings"
    return base / "findings"


def scan(a: argparse.Namespace) -> int:
    p: Project = load_project(a.project)
    head = git(p.root, "rev-parse", "HEAD") or ""
    rev = head[:10]
    day = a.day or dt.date.today().isoformat()
    out = Path(a.out).expanduser() if a.out else default_out()
    led = Ledger(ledger_path(p.name))
    read_line = LineReader(p.root)
    said = []
    tools = [t.strip() for t in a.tools.split(",") if t.strip()]
    t0 = time.time()

    if "ruff" in tools and p.python_paths:
        r = runners.run_ruff(p, out / f"{p.name}-ruff.sarif")
        found = with_fingerprints(attach_text(sarif.read_file(r.sarif, p.root), read_line))
        m = led.merge("ruff", found, r.files, day, version=r.version, config=r.config, rev=rev)
        said.append(f"ruff {r.version} ({r.config}): {len(r.files):,} files, {m.found:,} open, "
                    f"{m.new:,} new, {m.fixed:,} fixed")  # fmt: skip
        print(said[-1], flush=True)

    if "clang-tidy" in tools and p.cpp is not None:
        units = runners.tidy_units(p)
        if not units:
            said.append("clang-tidy: no compile database or no units; skipped")
            print(said[-1], flush=True)
        else:
            last = led.get("clang-tidy:rev")
            changed = runners.changed_since(p.root, last) if last else set()
            cursor = int(led.get("clang-tidy:cursor", "0") or 0) % len(units)
            seen = json.loads(led.get("clang-tidy:seen", "{}") or "{}")
            if not seen and cursor:  # scanned by rotation before scan days were kept per file
                (was,) = led.db.execute(
                    "SELECT max(day) FROM scan WHERE tool = 'clang-tidy'"
                ).fetchone()
                seen = dict.fromkeys(units[:cursor], was or day)
            order = a.order
            scores = file_scores(p, a.uri, a.database) if order == "hot" else {}
            if order == "hot" and not scores:
                order = "rotate (no file scores in the graph)"
            if scores:
                chosen = runners.rank(units, changed, scores, seen, a.max_files)
            else:
                chosen = runners.choose(units, changed, cursor, a.max_files)
            print(f"clang-tidy: {len(units):,} units; {len(changed & set(units))} changed since "
                  f"{last or 'no earlier scan'}; {len(chosen)} chosen ({order} order), "
                  f"{a.jobs} at a time, {a.minutes:g} min budget", flush=True)  # fmt: skip
            r = runners.run_tidy(p, chosen, jobs=a.jobs, minutes=a.minutes, timeout=a.timeout)
            sarif.write("clang-tidy", r.version, r.findings, p.root,
                        out / f"{p.name}-clang-tidy.sarif")  # fmt: skip
            found = with_fingerprints(attach_text(r.findings, read_line))
            config = ".clang-tidy (project's own)" if (p.root / ".clang-tidy").is_file() else "-"
            m = led.merge("clang-tidy", found, r.done, day, version=r.version, config=config,
                          rev=rev)  # fmt: skip
            started = set(r.done) | set(r.failed)
            rotated = sum(1 for u in started if u not in changed)
            led.put("clang-tidy:cursor", str((cursor + rotated) % len(units)))
            seen.update({u: day for u in started})
            led.put("clang-tidy:seen", json.dumps(seen, sort_keys=True))
            if not (changed & set(units)) - started:
                led.put("clang-tidy:rev", head)
            said.append(f"clang-tidy {r.version}: {len(r.done)} files ({len(r.failed)} timed out"
                        f"{', budget reached' if r.stopped else ''}), {m.found:,} found, "
                        f"{m.new:,} new, {m.fixed:,} fixed")  # fmt: skip
            print(said[-1], flush=True)

    for tool in tools:
        first, new, fixed = led.since_first(tool)
        if first and first < day:
            said.append(f"{tool} since {first}: {new:,} new in files read before, {fixed:,} fixed")
            print(said[-1], flush=True)

    if not said:
        print(f"{p.name}: no tool has files to read")
        led.close()
        return 3

    led.close()
    if not a.no_graph:
        said.append(to_graph(p, head, day, a.uri, a.database))
        print(said[-1])
    print(f"{p.name}: " + "; ".join(said) + f" ({time.time() - t0:.0f} s)")
    return 0


def file_scores(p: Project, uri: str | None, database: str | None) -> dict[str, float]:
    """Importance of each file the graph holds for the project: (1 + users outside the file)
    x (1 + commits). Empty when the graph cannot be read (the caller falls back to rotation)."""
    try:
        from codegraph_store import settings
        from neo4j import GraphDatabase

        conn = settings.resolve(uri, database)
        with GraphDatabase.driver(conn.uri, auth=conn.credentials()) as driver:
            recs = driver.execute_query(
                "MATCH (f:File {project: $p}) RETURN f.path AS path, "
                "(1 + coalesce(f.users_outside, f.users, 0)) * (1 + coalesce(f.commits, 0)) "
                "AS score",
                p=p.name,
                database_=conn.database,
            ).records
        return {r["path"]: float(r["score"]) for r in recs}
    except Exception as e:  # noqa: BLE001 - any failure means: no scores, rotate instead
        print(f"clang-tidy: file scores not read ({type(e).__name__}: {e})", flush=True)
        return {}


def to_graph(p: Project, head: str, day: str, uri: str | None, database: str | None) -> str:
    """Write the project's findings from its ledger to the graph, replacing the last ones."""
    from codegraph_store import settings
    from codegraph_store.lock import writer
    from neo4j import GraphDatabase

    from .neo4j_io import read_functions, rows, write

    conn = settings.resolve(uri, database)
    since = (dt.date.fromisoformat(day) - dt.timedelta(days=FIXED_SHOWN_DAYS)).isoformat()
    led = Ledger(ledger_path(p.name))
    entries = led.entries(fixed_since=since)
    led.close()
    with GraphDatabase.driver(conn.uri, auth=conn.credentials()) as driver:
        loaded = driver.execute_query(
            "MATCH (r:Run {project: $p}) RETURN r.rev AS rev", p=p.name, database_=conn.database
        ).records
        at_rev = same_revision(p.root, loaded[0]["rev"] if loaded else None, head)
        files = sorted({e.finding.file for e in entries})
        fns = read_functions(driver, conn.database, p.name, files) if at_rev else {}
        with writer(driver, conn.database, f"cg-findings {p.name}"):
            n = write(driver, conn.database, p.name, rows(p.name, entries, day, fns))
    where = "files and functions" if at_rev else "files only: the graph holds another revision"
    return (f"graph: {n['findings']:,} findings ({n['in_file']:,} in files, "
            f"{n['in_function']:,} in functions; {where}), {n['rules']} rules")  # fmt: skip


def write_cmd(a: argparse.Namespace) -> int:
    said = []
    for name in a.project:
        p = load_project(name)
        if not ledger_path(p.name).exists():
            said.append(f"{p.name}: no ledger yet")
            print(said[-1], flush=True)
            continue
        head = git(p.root, "rev-parse", "HEAD") or ""
        said.append(f"{p.name}: " + to_graph(p, head, a.day or dt.date.today().isoformat(),
                                               a.uri, a.database))  # fmt: skip
        print(said[-1], flush=True)
    print("; ".join(said))
    return 0


def show(a: argparse.Namespace) -> int:
    led = Ledger(ledger_path(a.project))
    day = a.day or dt.date.today().isoformat()
    since = (dt.date.fromisoformat(day) - dt.timedelta(days=FIXED_SHOWN_DAYS)).isoformat()
    picked = []
    for e in led.entries(fixed_since=since):
        f = e.finding
        if a.file and f.file != a.file:
            continue
        if a.line and not (f.line <= a.line <= f.last + a.near):
            continue
        if a.tool and f.tool != a.tool:
            continue
        if a.state and e.state(day) != a.state:
            continue
        if a.tag and a.tag not in tags(f.tool, f.rule):
            continue
        picked.append(e)
    picked.sort(key=lambda e: (e.finding.file, e.finding.line, e.finding.col))
    for e in picked[: a.limit]:
        f = e.finding
        print(f"{f.file}:{f.line}:{f.col}  {e.state(day):<9} {f.tool} {f.rule}  {f.message}")
    more = f" (first {a.limit} shown)" if len(picked) > a.limit else ""
    print(f"{len(picked):,} findings{more}")
    led.close()
    return 0


AREA_CLUSTERS = """
MATCH (n:Finding {project: $p})-[:FOUND_IN]->(f:File)
RETURN coalesce(toString(f.cluster), f.module, '-') AS area, count(n) AS findings,
       count(DISTINCT f) AS files
ORDER BY findings DESC LIMIT $top
"""
AREA_HOT = """
MATCH (n:Finding {project: $p})-[:FOUND_IN]->(f:File)
WITH f, count(n) AS findings
RETURN f.path AS path, findings, coalesce(f.commits, 0) AS commits,
       coalesce(f.users_outside, f.users, 0) AS users,
       findings * (1 + coalesce(f.commits, 0)) * (1 + coalesce(f.users_outside, f.users, 0))
       AS heat
ORDER BY heat DESC LIMIT $top
"""
AREA_IMPORTANT = """
MATCH (f:File {project: $p})
WITH f, (1 + coalesce(f.users_outside, f.users, 0)) * (1 + coalesce(f.commits, 0)) AS score
ORDER BY score DESC LIMIT $top
OPTIONAL MATCH (n:Finding)-[:FOUND_IN]->(f)
WITH f, count(n) AS findings
RETURN count(f) AS files, sum(CASE WHEN findings > 0 THEN 1 ELSE 0 END) AS with_findings,
       sum(findings) AS findings
"""


def areas(a: argparse.Namespace) -> int:
    """Where the findings sit: by cluster (else module), the hottest files (findings x commits
    x users outside the file), and how many of the most important files carry any. Read-only."""
    from codegraph_store import settings
    from neo4j import GraphDatabase

    conn = settings.resolve(a.uri, a.database)
    lines, said = [], []
    with GraphDatabase.driver(conn.uri, auth=conn.credentials()) as driver:
        for p in a.project:

            def q(cypher: str, p: str = p) -> list:
                return driver.execute_query(cypher, p=p, top=a.top, database_=conn.database).records

            imp = q(AREA_IMPORTANT)[0]
            clusters, hot = q(AREA_CLUSTERS), q(AREA_HOT)
            n, w, total = imp["files"], imp["with_findings"], imp["findings"]
            lines.append(f"# {p}: of the {n} most important files, {w} carry findings "
                         f"({total:,} in all)")  # fmt: skip
            lines.append("## areas (cluster, else module): findings, files")
            lines += [f"{r['area']}\t{r['findings']}\t{r['files']}" for r in clusters]
            lines.append("## hottest files: heat, findings, commits, users outside")
            lines += [
                f"{r['path']}\t{r['heat']}\t{r['findings']}\t{r['commits']}\t{r['users']}"
                for r in hot
            ]
            lines.append("")
            top = hot[0]["path"] if hot else "-"
            said.append(f"{p}: {imp['with_findings']}/{imp['files']} important files with "
                        f"findings; hottest {top}")  # fmt: skip
    text = "\n".join(lines)
    if a.out:
        out = Path(a.out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text)
    else:
        print(text)
    print("; ".join(said))
    return 0


def scans(a: argparse.Namespace) -> int:
    led = Ledger(ledger_path(a.project))
    for s in led.scans():
        print(
            f"{s['day']} {s['tool']:<10} {s['version']:<8} rev {s['rev']}  "
            f"{s['files']:>6,} files {s['found']:>7,} found {s['new']:>6,} new "
            f"{s['fixed']:>6,} fixed  ({s['config']})"
        )
    led.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    from codegraph_store import settings

    ap = argparse.ArgumentParser(
        prog="cg-findings",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="run the analyzers, record, write the graph")
    s.add_argument("--project", required=True)
    s.add_argument("--tools", default=",".join(TOOLS))
    s.add_argument("--out", help="folder for the SARIF files")
    s.add_argument("--max-files", type=int, default=400, help="clang-tidy: files per night")
    s.add_argument("--minutes", type=float, default=40, help="clang-tidy: time budget")
    s.add_argument("--jobs", type=int, default=8, help="clang-tidy: files at a time")
    s.add_argument("--timeout", type=int, default=600, help="clang-tidy: seconds per file")
    s.add_argument(
        "--order",
        choices=("rotate", "hot"),
        default="rotate",
        help="clang-tidy: after changed files, rotate by name, or hot first "
        "(never scanned, most used and most changed first; then oldest scan)",
    )
    s.add_argument("--no-graph", action="store_true", help="record in the ledger only")
    s.add_argument("--day", help="the scan's date (default today)")
    settings.add_arguments(s)
    s.set_defaults(fn=scan)
    w = sub.add_parser("write", help="write findings from the ledgers to the graph")
    w.add_argument("--project", nargs="+", required=True)
    w.add_argument("--day", help="the scans' date (default today)")
    settings.add_arguments(w)
    w.set_defaults(fn=write_cmd)
    sh = sub.add_parser("show", help="findings from the ledger")
    sh.add_argument("--project", required=True)
    sh.add_argument("--file")
    sh.add_argument("--line", type=int)
    sh.add_argument("--near", type=int, default=0, help="with --line: lines after it too")
    sh.add_argument("--state", choices=("new", "unchanged", "fixed"))
    sh.add_argument("--tool", choices=TOOLS)
    sh.add_argument("--tag")
    sh.add_argument("--limit", type=int, default=50)
    sh.add_argument("--day")
    sh.set_defaults(fn=show)
    sc = sub.add_parser("scans", help="the scans recorded in the ledger")
    sc.add_argument("--project", required=True)
    sc.set_defaults(fn=scans)
    ar = sub.add_parser("areas", help="where the findings sit in the graph (read-only)")
    ar.add_argument("--project", nargs="+", required=True)
    ar.add_argument("--top", type=int, default=50)
    ar.add_argument("--out", help="write the report here (default: print it)")
    settings.add_arguments(ar)
    ar.set_defaults(fn=areas)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
