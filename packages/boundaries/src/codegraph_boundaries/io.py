"""Inputs and output of the boundary lift: run directories, binding stubs, Neo4j.

The lift needs facts that ``cg-load`` does not load (``init``, ``callarg`` and unresolved
``pycall`` records), so it reads the run directories of the runs that are loaded. Stub text is
read with ``git show <rev>:<path>`` at the run's revision, so the checkout may have moved on.
"""

from __future__ import annotations

import json
import subprocess
import tomllib
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

from codegraph_schema.projects import load_project
from neo4j import Driver

from . import rules

RUNS_ROOT = Path("~/.cache/codegraph/runs").expanduser()
# What write() creates; must be active in packages/schema/linkml/code_analysis.yaml (tested).
WRITES_LABELS = {"Boundary", "Endpoint"}
WRITES_RELS = {"HAS_ENDPOINT", "DECLARES", "IMPLEMENTS", "USES", "GENERATES"}


@dataclass
class RunFacts:
    project: str
    rev: str
    inits: list[dict] = field(default_factory=list)
    callargs: list[dict] = field(default_factory=list)
    calls: list[dict] = field(default_factory=list)  # only from staticCallback_ wrappers
    pycalls: list[dict] = field(default_factory=list)  # only import / name tiers
    py_labels: dict[str, str] = field(default_factory=dict)
    py_files: dict[str, str] = field(default_factory=dict)


def boundary_records() -> list[dict]:
    text = resources.files("codegraph_boundaries").joinpath("boundaries.toml").read_text()
    return tomllib.loads(text)["boundary"]


def _run_info(run: Path) -> tuple[str, str]:
    for name in ("runs.jsonl", "python.jsonl", "git.jsonl"):
        p = run / name
        if p.exists():
            with p.open() as fh:
                r = json.loads(fh.readline())
            return r.get("project", "freecad"), r.get("rev") or r.get("freecad_rev", "")
    raise FileNotFoundError(f"{run}: no run record")


def run_project(run: Path) -> str:
    return _run_info(run)[0]


def read_run(run: Path) -> RunFacts:
    project, rev = _run_info(run)
    f = RunFacts(project, rev)
    for p in sorted((run / "tus").glob("*.jsonl")):
        with p.open(encoding="utf-8") as fh:
            for line in fh:
                if '"t":"init"' in line:
                    f.inits.append(json.loads(line))
                elif '"t":"callarg"' in line and ("ExtensionModule" in line or "_method#" in line):
                    f.callargs.append(json.loads(line))
                elif '"k":"calls"' in line and "@F@staticCallback_" in line:
                    f.calls.append(json.loads(line))
    seen = set()
    f.inits = [i for i in f.inits if not (i["var"] in seen or seen.add(i["var"]))]
    py = run / "python.jsonl"
    if py.exists():
        labels = {"pymod": "PyModule", "pyclass": "PyClass", "pyfunc": "PyFunc"}
        with py.open(encoding="utf-8") as fh:
            for line in fh:
                r = json.loads(line)
                t = r["t"]
                if t in labels:
                    f.py_labels[r["id"]] = labels[t]
                    f.py_files[r["id"]] = r["file"]
                elif t == "pycall" and r["tier"] in ("import", "name"):
                    f.pycalls.append(r)
    return f


def stubs_at(project: str, rev: str, root: Path | None = None) -> dict[str, str]:
    """Every tracked ``*.pyi`` of the checkout, as it was at ``rev``."""
    root = root or load_project(project).root
    sha = rev.rsplit("-g", 1)[-1]

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(root), *args], capture_output=True, text=True, check=True
        ).stdout

    paths = git("ls-tree", "-r", "--name-only", sha).split()
    out = {}
    for p in (p for p in paths if p.endswith(".pyi")):
        out[p] = git("show", f"{sha}:{p}")
    return out


def build(facts: list[RunFacts], stubs: dict[str, dict[str, str]]) -> dict[str, rules.Lift]:
    """One Lift per project; boundary ids come from boundaries.toml by project."""
    by_project = {p: b["id"] for b in boundary_records() for p in b["projects"]}
    lifts = {}
    for f in facts:
        boundary = by_project.get(f.project)
        if boundary is None:
            continue
        lift = rules.Lift()
        rules.cpython_tables(lift, f.inits, boundary)
        pyi = stubs.get(f.project, {})
        module_stubs = [p for p in pyi if p.endswith(".module.pyi")]
        rules.freecad_module_stubs(lift, f.inits, module_stubs, boundary)
        rules.pycxx_modules(lift, f.callargs, boundary)
        rules.static_callbacks(lift, f.calls)
        generated = {i["file"] for i in f.inits if i["file"].startswith("build/")}
        class_stubs = {p: t for p, t in pyi.items() if not p.endswith(".module.pyi")}
        rules.stub_declarations(lift, class_stubs, generated)
        rules.python_uses(lift, f.pycalls, f.py_labels, f.py_files)
        lifts[f.project] = lift
    return lifts


def loaded_runs(driver: Driver, db: str, runs_root: Path = RUNS_ROOT) -> list[Path]:
    recs = driver.execute_query("MATCH (r:Run) RETURN r.id AS id", database_=db).records
    return [runs_root / r["id"] for r in recs if (runs_root / r["id"]).is_dir()]


def write(driver: Driver, db: str, lifts: dict[str, rules.Lift]) -> dict[str, int]:
    """Replace every Boundary, Endpoint and lift-made GENERATES edge, in one transaction."""
    counts: dict[str, int] = {}
    records = {b["id"]: b for b in boundary_records()}
    with driver.session(database=db) as s:
        s.run(
            "CREATE CONSTRAINT endpoint_uid IF NOT EXISTS FOR (e:Endpoint) REQUIRE e.uid IS UNIQUE"
        )
        s.run("CREATE CONSTRAINT boundary_id IF NOT EXISTS FOR (b:Boundary) REQUIRE b.id IS UNIQUE")
        with s.begin_transaction() as tx:

            def run(q: str, **kw) -> int:
                c = tx.run(q, **kw).consume().counters
                return (
                    c.nodes_created
                    + c.relationships_created
                    + c.nodes_deleted
                    + c.relationships_deleted
                )

            counts["deleted"] = run("MATCH (n) WHERE n:Endpoint OR n:Boundary DETACH DELETE n")
            counts["deleted"] += run(
                "MATCH ()-[g:GENERATES {derived_by: $d}]->() DELETE g", d=rules.DERIVED_BY
            )
            for project, lift in lifts.items():
                used = {ep.boundary for ep in lift.endpoints.values()}
                for bid in used:
                    b = records[bid]
                    run(
                        "MERGE (b:Boundary {id: $id}) SET b.title = $title, "
                        "b.mechanisms = $mechanisms, b.description = $description",
                        id=bid,
                        title=b["title"],
                        mechanisms=b["mechanisms"],
                        description=b["description"],
                    )
                eps = [
                    {
                        "uid": e.uid,
                        "scheme": e.scheme,
                        "key": e.key,
                        "endpoint_kind": e.kind,
                        "b": e.boundary,
                    }
                    for e in lift.endpoints.values()
                ]
                counts["Endpoint"] = (
                    counts.get("Endpoint", 0)
                    + run(
                        "UNWIND $rows AS r MATCH (b:Boundary {id: r.b}) "
                        "MERGE (e:Endpoint {uid: r.uid}) SET e.scheme = r.scheme, e.key = r.key, "
                        "e.endpoint_kind = r.endpoint_kind, e.pattern = false "
                        "MERGE (b)-[:HAS_ENDPOINT]->(e)",
                        rows=eps,
                    )
                    // 2
                )  # MERGE: an endpoint may be named by two projects (boundary B, C)
                groups: dict[tuple[str, str], list[dict]] = {}
                for link in lift.links:
                    groups.setdefault((link.rel, link.src_label), []).append(
                        {"a": f"{project}:{link.src}", "b": link.dst, "props": link.props}
                    )
                for (rel, label), rows in sorted(groups.items()):
                    if rel == "GENERATES":
                        rows = [r | {"b": f"{project}:{r['b']}"} for r in rows]
                        dst = "(b:File {uid: r.b})"
                    else:
                        dst = "(b:Endpoint {uid: r.b})"
                    n = run(
                        f"UNWIND $rows AS r MATCH (a:{label} {{uid: r.a}}) MATCH {dst} "
                        f"CREATE (a)-[x:{rel}]->(b) SET x = r.props",
                        rows=rows,
                    )
                    counts[f"{rel} from {label}"] = counts.get(f"{rel} from {label}", 0) + n
                    counts[f"{rel} from {label} (not found)"] = len(rows) - n
            tx.commit()
    return counts
