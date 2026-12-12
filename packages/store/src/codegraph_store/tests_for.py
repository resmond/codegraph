"""cg-tests-for: the tests that reach a function, C++ and Python, closest first.

    uv run cg-tests-for Part::TopoShape::makeElementCut
    uv run cg-tests-for Mod.Draft.draftutils.utils.precision --top 10
    uv run cg-tests-for --diff HEAD~1            functions changed since a commit
    uv run cg-tests-for --diff main..my-branch   functions changed on a branch

Walks the loaded graph backwards from the function: callers (``CALLS``), the base method a
virtual call goes through (``OVERRIDES``), whoever creates an object of the method's class (the
framework then calls the method: a recompute runs ``execute``), and the crossings between C++
and Python (``IMPLEMENTS`` / ``USES`` through an ``:Endpoint``, docs/boundaries.md), until it
meets tests.

Almost every test reaches almost everything through a few functions called from everywhere, so
reaching is not enough: each step costs 1, plus half the log2 of how many places call the same
thing (a step from a function with one caller says a lot, one from a function with a thousand
says little), plus a penalty when a Python call was matched by name only. Tests are listed by
the cost of their cheapest path. A low cost means "this test is about that function", not that
it is certain to run it: branches are not followed, and calls the graph does not hold are
missed (Python that creates a type by its name, ``addObject("Part::Box")``; calls on instances
of Python classes).

Read-only. Exit: 0 tests found for every function, 1 some function has none, 2 bad input.
"""

from __future__ import annotations

import argparse
import heapq
import json
import math
import re
import subprocess
import sys
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass

from codegraph_schema.projects import load_project

from . import settings

MAX_COST = 9.0  # beyond this a test is hardly more likely to run the function than any other
MAX_NODES = 6000  # expanded per function: past this the walk is in code every test uses
BY_NAME = 2.0  # penalty of a Python use matched by attribute name
FIXTURES = {"SetUp", "TearDown", "SetUpTestSuite", "TearDownTestSuite"} | {
    "setUp",
    "tearDown",
    "setUpClass",
    "tearDownClass",
}
# how sure a path is: its weakest step
TRUST = {"call": 0, "exact": 0, "typed": 1, "virtual": 2, "creates": 2, "pattern": 3}
TRUST_WORD = {0: "sure", 1: "typed", 2: "likely", 3: "by name"}


@dataclass(frozen=True)
class Node:
    uid: str
    name: str  # last part of the name
    qname: str  # C++ qualified name or Python id
    file: str = ""
    test: bool = False
    py: bool = False


@dataclass(frozen=True)
class Step:
    """How ``node`` gets to the function before it: a call, as its base method, an endpoint."""

    node: Node
    how: str = "call"  # a key of TRUST
    via: str = ""  # the endpoint's key
    candidates: int = 1  # ``pattern``: how many have that name; ``virtual``: how many override it


@dataclass
class Found:
    test: str
    cost: float
    steps: int
    trust: str
    fixture: bool  # a set-up or tear-down: every test of its class runs it
    file: str
    path: list[str]


def is_test(n: Node) -> bool:
    if not n.test or "DISABLED_" in n.qname:  # gtest does not run those
        return False
    if n.name in FIXTURES:
        return True
    return n.name.startswith("test") if n.py else n.name == "TestBody"


def step_cost(step: Step, fan_in: int) -> float:
    if step.how == "virtual":  # a call of the base runs one of its overrides; the base's own
        return 1.0 + math.log2(max(step.candidates, 1))  # callers are counted on the next step
    cost = 1.0 + 0.5 * math.log2(max(fan_in, 1))
    if step.how == "creates":
        cost += 2.0  # created is not yet called
    if step.how == "pattern":
        cost += BY_NAME + math.log2(max(step.candidates, 1))
    return cost


def search(
    start: Node,
    before: Callable[[list[Node]], dict[str, list[Step]]],
    top: int = 20,
    max_cost: float = MAX_COST,
    max_nodes: int = MAX_NODES,
) -> list[Found]:
    """The ``top`` cheapest tests that reach ``start``. ``before(nodes)`` gives, per uid, the
    steps into it; it is asked in batches, for all nodes within one step of the cheapest."""
    best: dict[str, float] = {start.uid: 0.0}
    back: dict[str, tuple[Node | None, Step]] = {start.uid: (None, Step(start))}
    heap: list[tuple[float, str]] = [(0.0, start.uid)]
    nodes = {start.uid: start}
    done: set[str] = set()
    found: list[Found] = []
    while heap and len(done) < max_nodes:
        low = heap[0][0]
        batch: list[Node] = []
        while heap and heap[0][0] < low + 1.0:  # every step costs at least 1: these are final
            cost, uid = heapq.heappop(heap)
            if uid in done or cost > best[uid]:
                continue
            done.add(uid)
            n = nodes[uid]
            if is_test(n) and uid != start.uid:
                found.append(_found(n, cost, back))
            else:
                batch.append(n)
        if len(found) >= top:
            break
        for uid, steps in before(batch).items() if batch else ():
            as_base = back[uid][1].how == "virtual"
            if as_base:  # neither an override that calls its base's method nor creating an
                # object of the base class gets to another override
                name = nodes[uid].name
                steps = [
                    s
                    for s in steps
                    if s.how == "virtual" or (s.how != "creates" and s.node.name != name)
                ]
            creators = sum(s.how == "creates" for s in steps)
            fan_in = sum(s.how not in ("virtual", "creates") for s in steps)
            for s in steps:
                cost = best[uid] + step_cost(s, creators if s.how == "creates" else fan_in)
                if cost <= max_cost and cost < best.get(s.node.uid, math.inf):
                    best[s.node.uid] = cost
                    back[s.node.uid] = (nodes[uid], s)
                    nodes[s.node.uid] = s.node
                    heapq.heappush(heap, (cost, s.node.uid))
    return sorted(found, key=lambda f: (f.cost, f.test))[:top]


def _found(n: Node, cost: float, back: dict) -> Found:
    path, worst, node = [], 0, n
    while True:
        prev, step = back[node.uid]
        path.append(node.qname)
        if prev is None:
            break
        worst = max(worst, TRUST[step.how])
        if step.via:
            path.append(f"[{step.via}]")
        node = prev
    steps = sum(not p.startswith("[") for p in path) - 1
    return Found(
        n.qname, round(cost, 1), steps, TRUST_WORD[worst], n.name in FIXTURES, n.file, path
    )


# ---- how to run a test (FreeCAD's layout; other projects get the names only) -----------------
def gtest_filter(qname: str) -> str:
    """``Suite_name_Test::TestBody`` -> a --gtest_filter. The class name does not say which
    underscore parts suite from test, so each is ``?`` (any one character); the second form is
    for parameterised tests."""
    parts = qname.split("::")
    cls = parts[-2] if len(parts) > 1 else parts[0]
    if parts[-1] == "TestBody":
        name = cls.removesuffix("_Test").replace("_", "?")
        return f"{name}:*/{name}/*"
    return f"{cls}.*:*/{cls}.*"  # a fixture's SetUp


def py_target(qname: str) -> str:
    """``Mod.Part.parttests.BRep_tests.BRepTests.testProject`` -> what ``FreeCADCmd -t`` loads:
    each workbench folder is on the path, so the name starts after it."""
    parts = qname.split(".")
    if parts[0] == "Mod" and len(parts) > 2:
        parts = parts[2:]
    if parts[-1] in FIXTURES:
        parts = parts[:-1]
    return ".".join(parts)


def commands(found: Iterable[Found], build: str = "build/release") -> list[str]:
    """One command per gtest binary and per Python test, from the checkout's root."""
    filters: dict[str, list[str]] = defaultdict(list)
    py: list[str] = []
    for f in found:
        if f.file.startswith("tests/src/"):
            parts = f.file.split("/")
            area = parts[3] if parts[2] == "Mod" else parts[2]
            filters[area].append(gtest_filter(f.test))
        elif f.file.endswith(".py"):
            py.append(py_target(f.test))
    out = [
        f"{build}/tests/{area}_tests_run --gtest_filter='{':'.join(dict.fromkeys(fs))}'"
        for area, fs in sorted(filters.items())
    ]
    return out + [f"{build}/bin/FreeCADCmd -t {t}" for t in dict.fromkeys(py)]


# ---- changed functions -----------------------------------------------------------------------
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@")


def changed_lines(diff: str) -> dict[str, list[tuple[int, int]]]:
    """``git diff -U0`` -> per file of the old side, the line ranges changed (for lines only
    added: the line they follow)."""
    out: dict[str, list[tuple[int, int]]] = defaultdict(list)
    file = None
    for line in diff.splitlines():
        if line.startswith("--- "):
            name = line[4:].split("\t")[0]
            file = name[2:] if name.startswith("a/") else None  # /dev/null: a new file
        elif file and (m := _HUNK.match(line)):
            first, n = int(m[1]), int(m[2] if m[2] is not None else 1)
            out[file].append((first, first + max(n, 1) - 1))
    return dict(out)


# ---- the graph -------------------------------------------------------------------------------
_NODE = (
    "{{uid: {0}.uid, name: {0}.name, qname: coalesce({0}.qname, {0}.id), file: {0}.file, "
    "test: coalesce({0}.test, false), py: {0}:PyFunc}}"
)
# a read runs the getter, a write the setter
_ROLES = "im.role = CASE u.role WHEN 'reads' THEN 'get' WHEN 'writes' THEN 'set' ELSE 'call' END"
BEFORE = [
    f"""UNWIND $cpp AS uid MATCH (f:Symbol {{uid: uid}})<-[:CALLS]-(c:Function)
    RETURN uid, {_NODE.format("c")} AS n, 'call' AS how, '' AS via, 1 AS k""",
    f"""UNWIND $cpp AS uid MATCH (f:Symbol {{uid: uid}})-[:OVERRIDES]->(b:Function)
    WHERE NOT coalesce(b.external, false)
    RETURN uid, {_NODE.format("b")} AS n, 'virtual' AS how, '' AS via,
           COUNT {{ (b)<-[:OVERRIDES*1..4]-() }} AS k""",
    f"""UNWIND $cpp AS uid
    MATCH (f:Symbol {{uid: uid}})<-[:CONTAINS]-(k:Class)<-[:USES_TYPE]-(c:Function {{test: true}})
    WHERE 'virtual' IN coalesce(f.flags, [])
    RETURN uid, {_NODE.format("c")} AS n, 'creates' AS how, k.qname AS via, 1 AS k""",
    f"""UNWIND $py AS uid
    MATCH (f:PyFunc {{uid: uid}})<-[:CONTAINS]-(k:PyClass)<-[:CALLS]-(c:PyFunc)
    RETURN uid, {_NODE.format("c")} AS n, 'creates' AS how, k.id AS via, 1 AS k""",
    f"""UNWIND $py AS uid MATCH (f:PyFunc {{uid: uid}})<-[:CALLS]-(c:PyFunc)
    RETURN uid, {_NODE.format("c")} AS n, 'call' AS how, '' AS via, 1 AS k""",
    f"""UNWIND $cpp AS uid
    MATCH (f:Symbol {{uid: uid}})-[im:IMPLEMENTS]->(e:Endpoint)<-[u:USES]-(c:PyFunc)
    WHERE NOT coalesce(im.wrapper, false) AND {_ROLES}
    RETURN uid, {_NODE.format("c")} AS n, u.trust AS how, e.key AS via,
           coalesce(u.candidates, 1) + coalesce(u.py_candidates, 0) AS k""",
    f"""UNWIND $cpp AS uid
    MATCH (f:Symbol {{uid: uid}})-[im:IMPLEMENTS]->(e:Endpoint)<-[u:USES]-(c:Function)
    WHERE NOT coalesce(im.wrapper, false) AND {_ROLES}
    RETURN uid, {_NODE.format("c")} AS n, u.trust AS how, e.key AS via,
           coalesce(u.candidates, 1) AS k""",
    f"""UNWIND $py AS uid
    MATCH (f:PyFunc {{uid: uid}})-[:IMPLEMENTS]->(e:Endpoint)<-[u:USES]-(c:Function)
    RETURN uid, {_NODE.format("c")} AS n, u.trust AS how, e.key AS via, 1 AS k""",
]


class GraphReader:
    """The steps into nodes, from Neo4j, each node asked for once."""

    def __init__(self, session, project: str) -> None:
        self.s, self.project = session, project
        self.cache: dict[str, list[Step]] = {}

    def before(self, nodes: list[Node]) -> dict[str, list[Step]]:
        new = [n for n in nodes if n.uid not in self.cache]
        if new:
            params = {
                "cpp": [n.uid for n in new if not n.py],
                "py": [n.uid for n in new if n.py],
            }
            steps: dict[str, dict[tuple, Step]] = {n.uid: {} for n in new}
            for q in BEFORE:
                for r in self.s.run(q, **params):
                    s = Step(Node(**r["n"]), r["how"], r["via"], r["k"])
                    old = steps[r["uid"]].get(s.node.uid)
                    if old is None or step_cost(s, 1) < step_cost(old, 1):
                        steps[r["uid"]][s.node.uid] = s
            self.cache |= {u: list(d.values()) for u, d in steps.items()}
        return {n.uid: self.cache[n.uid] for n in nodes}

    def named(self, name: str) -> list[Node]:
        """Functions with this qualified name or id; failing that, ending in it."""
        sep = "::" if "::" in name else "."
        for where in ("x = $name", "x ENDS WITH $tail"):
            q = f"""CALL () {{
              MATCH (f:Function {{project: $p}}) WITH f, f.qname AS x WHERE {where} RETURN f
              UNION MATCH (f:PyFunc {{project: $p}}) WITH f, f.id AS x WHERE {where} RETURN f }}
              RETURN {_NODE.format("f")} AS n, coalesce(f.def, true) AS def ORDER BY n.qname"""
            rows = list(self.s.run(q, p=self.project, name=name, tail=sep + name))
            defs = [r for r in rows if r["def"]]  # a declaration only when that is all there is
            if hits := [Node(**r["n"]) for r in defs or rows]:
                return hits
        return []

    def at(self, lines: dict[str, list[tuple[int, int]]]) -> tuple[list[Node], list[str]]:
        """The functions defined over these lines (the innermost), and the files with changes
        outside any function."""
        hits: dict[str, Node] = {}
        outside = set()
        q = f"""UNWIND [1, 2] AS part CALL (part) {{
            WITH part WHERE part = 1 MATCH (f:Function {{project: $p, file: $file}})
            WHERE f.def AND f.end >= $a AND f.line <= $b RETURN f
            UNION WITH part WHERE part = 2 MATCH (f:PyFunc {{project: $p, file: $file}})
            WHERE f.end >= $a AND f.line <= $b RETURN f }}
            RETURN {_NODE.format("f")} AS n, f.line AS line, f.end AS end"""
        for file, ranges in lines.items():
            for a, b in ranges:
                rows = list(self.s.run(q, p=self.project, file=file, a=a, b=b))
                inner = [
                    r
                    for r in rows
                    if not any(
                        o is not r
                        and r["line"] <= o["line"]
                        and o["end"] <= r["end"]
                        # the change lies wholly in the inner one
                        and o["line"] <= a
                        and b <= o["end"]
                        for o in rows
                    )
                ]
                if not inner:
                    outside.add(file)
                for r in inner:
                    n = Node(**r["n"])
                    hits[n.uid] = n
        return sorted(hits.values(), key=lambda n: n.qname), sorted(outside)

    def revision(self) -> str:
        r = self.s.run("MATCH (r:Run {project: $p}) RETURN r.rev AS rev LIMIT 1", p=self.project)
        row = r.single()
        return row["rev"] if row else ""


def _git(root: str, *args: str) -> str:
    r = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


def _changed(reader: GraphReader, root: str, spec: str) -> list[Node]:
    base = spec.partition("..")[0] or "HEAD"
    if ".." in spec:  # a branch's own changes: from where it left the other one
        a, _, b = spec.replace("...", "..").partition("..")
        base = _git(root, "merge-base", a or "HEAD", b or "HEAD").strip()
        args = [base, b or "HEAD"]
    else:
        args = [spec]
    lines = changed_lines(_git(root, "diff", "-U0", "--no-color", "--no-ext-diff", *args))
    rev = reader.revision()
    if rev and lines:
        moved = _git(root, "diff", "--name-only", rev, base, "--", *lines).split()
        if moved:
            print(
                f"note: {len(moved)} changed file(s) differ between the loaded graph ({rev}) and "
                f"{base[:12]}, so the functions found in them may be off: {', '.join(moved[:5])}",
                file=sys.stderr,
            )
    nodes, outside = reader.at(lines)
    if outside:
        print(f"note: changes outside any known function in {', '.join(outside)}", file=sys.stderr)
    return [n for n in nodes if not n.test]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("function", nargs="*", help="C++ qualified name or Python id (or its end)")
    ap.add_argument("--diff", metavar="REV|A..B", help="functions changed in the checkout")
    ap.add_argument("--project", default="freecad")
    ap.add_argument("--root", help="checkout for --diff (default: the profile's)")
    ap.add_argument("--top", type=int, default=15, help="tests per function (default 15)")
    ap.add_argument("--max-cost", type=float, default=MAX_COST)
    ap.add_argument("--paths", action="store_true", help="show how each test gets there")
    ap.add_argument("--json", action="store_true")
    settings.add_arguments(ap, "--db")
    a = ap.parse_args(argv)
    if not a.function and not a.diff:
        ap.error("name a function, or give --diff")

    from neo4j import READ_ACCESS, GraphDatabase

    conn = settings.resolve(a.uri, a.database)
    with GraphDatabase.driver(conn.uri, auth=conn.credentials()) as driver:
        with driver.session(database=conn.database, default_access_mode=READ_ACCESS) as s:
            reader = GraphReader(s, a.project)
            targets: list[Node] = []
            for name in a.function:
                hits = reader.named(name)
                if not hits:
                    print(f"no function {name!r} in {a.project}", file=sys.stderr)
                    return 2
                targets += hits
            if a.diff:
                root = a.root or str(load_project(a.project).root)
                targets += _changed(reader, root, a.diff)
            results = [(n, search(n, reader.before, a.top, a.max_cost)) for n in targets]

    if a.json:
        print(
            json.dumps([{"function": n.qname, "tests": [asdict(f) for f in r]} for n, r in results])
        )
    else:
        _print(results, a.paths, a.project)
    return int(any(not r for _, r in results))


def _print(results: list[tuple[Node, list[Found]]], paths: bool, project: str) -> None:
    for n, found in results:
        if not found:
            continue
        print(f"{n.qname}  ({n.file})")
        for f in found:
            each = "  (set-up: every test of the class)" if f.fixture else ""
            print(f"  {f.cost:5.1f}  {f.steps} steps  {f.trust:<8} {f.test}{each}")
            if paths:
                print("         " + " <- ".join(reversed(f.path)))
    if none := [f"{n.qname}  ({n.file})" for n, found in results if not found]:
        print(f"No test found for {len(none)} of {len(results)} functions:")
        for x in none:
            print(f"  {x}")
    if project == "freecad" and (cmds := commands(f for _, found in results for f in found)):
        print("\nTo run them, from the checkout:")
        for c in cmds:
            print(f"  {c}")


if __name__ == "__main__":
    sys.exit(main())
