"""cg-writers-between: the functions on a code-path from one call to another that write a field.

    uv run cg-writers-between App::Document::getDependencyList App::DocumentObject::execute \\
        --field App::DocumentObject::StatusBits
    uv run cg-writers-between graphkit_core.work_items.materials.check_format \\
        graphkit_core.versioned.write_new --field graphkit_core.versioned.X --project graphkit-core

"The data was fine at A and is corrupt at B: who on the way writes it?" A and B are calls (the
functions called, by C++ qualified name or Python id). Code-paths level 3, narrowed
(docs/code-paths.md):

1. The callers where they meet: functions that lead, through their calls, both to A and to B (up to
   --depth calls above each), with a code-path in their own control flow from a call leading to A to
   a call leading to B. When A and B are called from one function, that function is the one. A
   meeting that only happens inside one call of a lower meeting is left to the lower one.
2. The chop in each: the blocks on some code-path from the first call to the second (forward over
   ``NEXT`` from one, backward from the other, keep what both reach), then everything the calls made
   in the chop can run (``INTO``, whole functions, as starter query 27).
3. The writers: who of those writes the field (``WRITES``: C++ ``Field`` or ``Variable`` by
   qualified name, Python ``PyField`` by id). In the meeting function only the writes inside the
   chop count.

Read-only. Exit: 0 writers found, 1 none (the limits still apply), 2 bad input.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import deque
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from typing import Protocol

from . import settings

DEPTH = 4  # calls above A and above B searched for a meeting
MAX_UP = 20_000  # functions reached upwards before the search stops widening
MAX_DOWN = 20_000  # functions the chop's calls can run before the walk stops

LIMITS = [
    "Block granularity: a block holding the call to A is in the chop as a whole, and everything "
    "its calls run counts, including what runs before A inside them (and after B in the block "
    "holding B).",
    "A virtual C++ call goes to the method named, not its overriders; a Python call the loader "
    "could not resolve is no edge (docs/schema-guide.md, known limits).",
    "Writes through references or pointers to a field are not seen; every object's field is one "
    "field.",
    "Python: only fields set through self / cls (or a class body); obj.x = 1 from outside the "
    "class is not linked.",
    "Branches inside expressions (&&, ||, ?:, conditional expressions) do not branch; C++ raises "
    "only at a throw statement.",
]


@dataclass(frozen=True)
class Block:
    id: str
    fn: str
    line: int
    end: int
    nexts: tuple[str, ...] = ()
    calls: tuple[tuple[str, tuple[int, ...]], ...] = ()  # (callee fn, call lines)


@dataclass(frozen=True)
class Write:
    fn: str
    lines: tuple[int, ...]
    ops: tuple[str, ...]
    block: str | None = None  # Python with flow: the block that writes


class Flow(Protocol):
    def callers(self, fns: set[str]) -> dict[str, set[str]]: ...
    def blocks(self, fns: set[str]) -> dict[str, list[Block]]: ...
    def calls(self, fns: set[str]) -> dict[str, list[tuple[str, tuple[int, ...]]]]: ...


@dataclass
class Writer:
    fn: str
    lines: list[int]
    ops: list[str]
    path: list[tuple[str, int]]  # (function, the line it calls the next one from), meeting first
    in_meeting: bool
    name: str = ""
    file: str = ""


@dataclass
class Meeting:
    fn: str
    a_lines: list[int]
    b_lines: list[int]
    chop: int  # blocks
    reach: int  # functions the chop's calls can run
    writers: list[Writer] = field(default_factory=list)
    name: str = ""
    file: str = ""
    cut_short: bool = False


@dataclass
class Answer:
    meetings: list[Meeting]
    searched_up: dict[str, int]  # functions reached above A and above B
    cut_short: bool = False
    limits: list[str] = field(default_factory=lambda: list(LIMITS))


# ---- the rules, without a database -------------------------------------------------------------


def ancestors(start: set[str], flow: Flow, depth: int, cap: int = MAX_UP) -> tuple[dict, bool]:
    """Every function that leads to one in ``start`` through at most ``depth`` calls, with its
    distance."""
    dist = dict.fromkeys(start, 0)
    frontier = set(start)
    for d in range(1, depth + 1):
        if not frontier:
            break
        up = flow.callers(frontier)
        frontier = {c for cs in up.values() for c in cs if c not in dist}
        for c in frontier:
            dist[c] = d
        if len(dist) > cap:
            return dist, True
    return dist, False


def chop(blocks: list[Block], starts: Iterable[str], ends: Iterable[str]) -> set[str]:
    """Blocks on some code-path from a start block to an end block (both included)."""
    nexts = {b.id: b.nexts for b in blocks}
    before: dict[str, list[str]] = {b.id: [] for b in blocks}
    for b in blocks:
        for n in b.nexts:
            before.setdefault(n, []).append(b.id)
    return _reach(starts, nexts) & _reach(ends, before)


def _reach(starts: Iterable[str], edges: dict) -> set[str]:
    seen, todo = set(starts), deque(starts)
    while todo:
        for n in edges.get(todo.popleft(), ()):
            if n not in seen:
                seen.add(n)
                todo.append(n)
    return seen


def innermost(blocks: list[Block], line: int) -> Block | None:
    """The smallest block over a line (a compound statement's block spans its body)."""
    over = [b for b in blocks if b.line <= line <= b.end]
    return min(over, key=lambda b: (b.end - b.line, -b.line)) if over else None


def between(
    flow: Flow,
    a: set[str],
    b: set[str],
    writes: list[Write],
    depth: int = DEPTH,
    max_down: int = MAX_DOWN,
) -> Answer:
    up_a, cut_a = ancestors(a, flow, depth)
    up_b, cut_b = ancestors(b, flow, depth)
    candidates = sorted(
        (f for f in up_a.keys() & up_b.keys() if up_a[f] and up_b[f]),
        key=lambda f: (max(up_a[f], up_b[f]), up_a[f] + up_b[f], f),
    )
    by_fn = flow.blocks(set(candidates))
    meetings: list[Meeting] = []
    met: set[str] = set()
    for c in candidates:
        blocks = by_fn.get(c, [])
        a_blocks = {x.id for x in blocks if any(f in up_a for f, _ in x.calls)}
        b_blocks = {x.id for x in blocks if any(f in up_b for f, _ in x.calls)}
        found = chop(blocks, a_blocks, b_blocks)
        if not found:
            continue
        met.add(c)  # a meeting, or one that a lower meeting explains
        if _through_lower(blocks, a_blocks, b_blocks, up_a, up_b, met - {c}):
            continue
        a_lines = sorted(
            {ln for x in blocks if x.id in a_blocks for f, ls in x.calls if f in up_a for ln in ls}
        )
        b_lines = sorted(
            {ln for x in blocks if x.id in b_blocks for f, ls in x.calls if f in up_b for ln in ls}
        )
        meetings.append(Meeting(c, a_lines, b_lines, len(found), 0))
        _writers(flow, meetings[-1], blocks, found, writes, max_down)
    return Answer(meetings, {"a": len(up_a), "b": len(up_b)}, cut_a or cut_b)


def _through_lower(blocks, a_blocks, b_blocks, up_a, up_b, met) -> bool:
    """Every call leading to A and every call leading to B is one call to a lower meeting: the
    code-path from A to B lies inside it (or runs from one round of a loop to the next through
    it)."""
    toward_a = {f for x in blocks if x.id in a_blocks for f, _ in x.calls if f in up_a}
    toward_b = {f for x in blocks if x.id in b_blocks for f, _ in x.calls if f in up_b}
    return toward_a == toward_b and len(toward_a) == 1 and toward_a <= met


def _writers(flow: Flow, m: Meeting, blocks, found, writes: list[Write], max_down: int) -> None:
    by_fn: dict[str, list[Write]] = {}
    for w in writes:
        by_fn.setdefault(w.fn, []).append(w)
    ids = {x.id: x for x in blocks}
    # in the meeting function: writes inside the chop only, by block where the graph has them
    own = by_fn.get(m.fn, [])
    by_block = [w for w in own if w.block is not None]
    lines: set[int] = set()
    ops: set[str] = set()
    for w in by_block or own:
        if w.block is not None:
            hit = list(w.lines) if w.block in found else []
        else:
            hit = [ln for ln in w.lines if (x := innermost(blocks, ln)) and x.id in found]
        if hit:
            lines.update(hit)
            ops.update(w.ops)
    if lines:
        m.writers.append(Writer(m.fn, sorted(lines), sorted(ops), [], True))
    # what the chop's calls can run, breadth first, with the way there
    parent: dict[str, tuple[str, int]] = {}
    frontier: dict[str, tuple[str, int]] = {}
    for bid in sorted(found):
        for f, ls in ids[bid].calls:
            if f != m.fn and f not in frontier:
                frontier[f] = (m.fn, min(ls) if ls else ids[bid].line)
    while frontier:
        parent |= frontier
        if len(parent) > max_down:
            m.cut_short = True
            break
        down = flow.calls(set(frontier))
        nxt: dict[str, tuple[str, int]] = {}
        for f in frontier:
            for g, ls in down.get(f, []):
                if g != m.fn and g not in parent and g not in nxt:
                    nxt[g] = (f, min(ls) if ls else 0)
        frontier = nxt
    m.reach = len(parent)
    for f in sorted(parent.keys() & by_fn.keys()):
        path, at = [], f
        while at != m.fn:
            p, line = parent[at]
            path.append((p, line))
            at = p
        ws = by_fn[f]
        whole = [w for w in ws if w.block is None] or ws  # the function's write, else its blocks'
        lines = sorted({ln for w in whole for ln in w.lines})
        ops = sorted({o for w in whole for o in w.ops})
        m.writers.append(Writer(f, lines, ops, path[::-1], False))


# ---- the graph ----------------------------------------------------------------------------------

_CALLERS = """MATCH (e:BasicBlock {project: $p, key: 'entry'}) WHERE e.fn IN $fns
MATCH (x:BasicBlock)-[:INTO]->(e) RETURN e.fn AS fn, collect(DISTINCT x.fn) AS callers"""
_BLOCKS = """MATCH (x:BasicBlock {project: $p}) WHERE x.fn IN $fns
OPTIONAL MATCH (x)-[:NEXT]->(n) WITH x, collect(n.id) AS nexts
OPTIONAL MATCH (x)-[i:INTO]->(e)
RETURN x.id AS id, x.fn AS fn, x.line AS line, coalesce(x.end, x.line) AS end, nexts,
       [c IN collect([e.fn, i.lines]) WHERE c[0] IS NOT NULL] AS calls"""
_CALLS = """MATCH (x:BasicBlock {project: $p})-[i:INTO]->(e) WHERE x.fn IN $fns
RETURN x.fn AS fn, e.fn AS callee, i.lines AS lines"""
_FIELD = """CALL () {
  MATCH (f:Symbol {project: $p, qname: $name}) WHERE f:Field OR f:Variable RETURN f UNION
  MATCH (f:PyField {project: $p, id: $name}) RETURN f }
MATCH (w)-[r:WRITES]->(f)
RETURN f.uid AS field, CASE WHEN w:BasicBlock THEN w.fn ELSE coalesce(w.usr, w.id) END AS fn,
       CASE WHEN w:BasicBlock THEN w.id END AS block, r.ops AS ops,
       coalesce(r.lines, r.sites) AS at"""
_FUNCS = """CALL () {
  MATCH (f:Symbol:Function {project: $p, qname: $name}) WHERE coalesce(f.def, true)
  RETURN f.usr AS fn UNION
  MATCH (f:PyFunc {project: $p, id: $name}) RETURN f.id AS fn }
MATCH (e:BasicBlock {project: $p, fn: fn, key: 'entry'}) RETURN DISTINCT fn"""
_NAMES = """CALL () {
  MATCH (f:Symbol {project: $p}) WHERE f.usr IN $fns
  RETURN f.usr AS fn, f.qname AS name, f.file AS file UNION
  MATCH (f:PyFunc {project: $p}) WHERE f.id IN $fns
  RETURN f.id AS fn, f.id AS name, f.file AS file }
RETURN fn, name, file"""


class GraphFlow:
    """Flow facts from Neo4j, each function asked for once."""

    def __init__(self, session, project: str) -> None:
        self.s, self.p = session, project
        self._up: dict[str, set[str]] = {}
        self._calls: dict[str, list] = {}

    def callers(self, fns: set[str]) -> dict[str, set[str]]:
        new = [f for f in fns if f not in self._up]
        for f in new:
            self._up[f] = set()
        for r in self.s.run(_CALLERS, p=self.p, fns=new):
            self._up[r["fn"]] = set(r["callers"])
        return {f: self._up[f] for f in fns}

    def blocks(self, fns: set[str]) -> dict[str, list[Block]]:
        out: dict[str, list[Block]] = {f: [] for f in fns}
        for r in self.s.run(_BLOCKS, p=self.p, fns=sorted(fns)):
            calls = tuple((c[0], tuple(c[1] or ())) for c in r["calls"])
            out[r["fn"]].append(
                Block(r["id"], r["fn"], r["line"] or 0, r["end"] or 0, tuple(r["nexts"]), calls)
            )
        return out

    def calls(self, fns: set[str]) -> dict[str, list[tuple[str, tuple[int, ...]]]]:
        new = [f for f in fns if f not in self._calls]
        for f in new:
            self._calls[f] = []
        for r in self.s.run(_CALLS, p=self.p, fns=new):
            self._calls[r["fn"]].append((r["callee"], tuple(r["lines"] or ())))
        return {f: self._calls[f] for f in fns}

    def functions(self, name: str) -> set[str]:
        return {r["fn"] for r in self.s.run(_FUNCS, p=self.p, name=name)}

    def writes(self, name: str) -> list[Write]:
        """One write per function (or block): a field declared in several places has several
        nodes."""
        got: dict[tuple, tuple[set, set]] = {}
        for r in self.s.run(_FIELD, p=self.p, name=name):
            lines, ops = got.setdefault((r["fn"], r["block"]), (set(), set()))
            lines.update(_line(x) for x in r["at"] or ())
            ops.update(r["ops"] or ())
        return [
            Write(f, tuple(sorted(ls)), tuple(sorted(os)), b)
            for (f, b), (ls, os) in sorted(got.items(), key=str)
        ]

    def field_exists(self, name: str) -> bool:
        q = """CALL () {
          MATCH (f:Symbol {project: $p, qname: $name}) WHERE f:Field OR f:Variable RETURN f UNION
          MATCH (f:PyField {project: $p, id: $name}) RETURN f }
        RETURN count(f) AS n"""
        return self.s.run(q, p=self.p, name=name).single()["n"] > 0

    def names(self, fns: set[str]) -> dict[str, tuple[str, str]]:
        return {
            r["fn"]: (r["name"], r["file"]) for r in self.s.run(_NAMES, p=self.p, fns=sorted(fns))
        }


def _line(at) -> int:
    """C++ sites are ``file:line:col``; Python lines are numbers."""
    return at if isinstance(at, int) else int(str(at).split(":")[-2])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument(
        "a", help="the call where the data was fine: function called (C++ qname or Python id)"
    )
    ap.add_argument("b", help="the call where it is wrong")
    ap.add_argument(
        "--field", required=True, help="C++ field or variable qname, or Python field id"
    )
    ap.add_argument("--project", default="freecad")
    ap.add_argument(
        "--depth", type=int, default=DEPTH, help=f"calls above A and B searched (default {DEPTH})"
    )
    ap.add_argument(
        "--meetings", type=int, default=5, help="meetings shown in full, closest first (default 5)"
    )
    ap.add_argument("--json", action="store_true")
    settings.add_arguments(ap, "--db")
    o = ap.parse_args(argv)

    from neo4j import READ_ACCESS, GraphDatabase

    conn = settings.resolve(o.uri, o.database)
    with GraphDatabase.driver(conn.uri, auth=conn.credentials()) as driver:
        with driver.session(database=conn.database, default_access_mode=READ_ACCESS) as s:
            g = GraphFlow(s, o.project)
            a, b = g.functions(o.a), g.functions(o.b)
            for name, fns in ((o.a, a), (o.b, b)):
                if not fns:
                    print(f"no function {name!r} with control flow in {o.project}", file=sys.stderr)
                    return 2
            if not g.field_exists(o.field):
                print(f"no field {o.field!r} in {o.project}", file=sys.stderr)
                return 2
            ans = between(g, a, b, g.writes(o.field), o.depth)
            fns = {m.fn for m in ans.meetings} | {
                x for m in ans.meetings for w in m.writers for x in [w.fn, *(p for p, _ in w.path)]
            }
            names = g.names(fns)
    for m in ans.meetings:
        m.name, m.file = names.get(m.fn, (m.fn, ""))
        for w in m.writers:
            w.name, w.file = names.get(w.fn, (w.fn, ""))
            w.path = [(names.get(p, (p, ""))[0], ln) for p, ln in w.path]
    if o.json:
        print(json.dumps(asdict(ans), indent=1))
    else:
        _print(ans, o)
    return 0 if any(m.writers for m in ans.meetings) else 1


def _print(ans: Answer, o) -> None:
    print(f"writers of {o.field} between {o.a} and {o.b} ({o.project})")
    if not ans.meetings:
        print(f"  no function within {o.depth} calls leads to {o.a} and then to {o.b}")
    for m in ans.meetings[: o.meetings]:
        short = " (cut short)" if m.cut_short else ""
        print(
            f"\nwhere they meet: {m.name}  {m.file}\n  toward A at line {_ls(m.a_lines)},"
            f" toward B at line {_ls(m.b_lines)}; chop {m.chop} blocks,"
            f" its calls run {m.reach} functions{short}"
        )
        if not m.writers:
            print("  no writer")
        for w in m.writers:
            where = "in the chop" if w.in_meeting else " -> ".join(f"{p}:{ln}" for p, ln in w.path)
            print(f"  {w.name}  {w.file}:{_ls(w.lines)}  {','.join(w.ops)}  via {where}")
    if rest := ans.meetings[o.meetings :]:
        print(f"\n{len(rest)} more meetings (--meetings {len(ans.meetings)} shows them):")
        for m in rest:
            print(f"  {m.name}  {m.file}  ({len(m.writers)} writes)")
    if ans.cut_short:
        print(f"\nnote: the search upwards stopped widening past {MAX_UP} functions")
    print("\nlimits:")
    for x in ans.limits:
        print(f"  - {x}")


def _ls(lines: list[int]) -> str:
    return ",".join(str(x) for x in lines[:6]) + (" ..." if len(lines) > 6 else "")
