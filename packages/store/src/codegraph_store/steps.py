"""A question that takes several queries, as data: read it, check its form, run its steps.

    uv run python -m codegraph_store.steps change-execute type=PartDesign::Pad [--record FILE]

The files are `questions/in-steps/*.toml` (form: questions/README.md). A step's input comes from
the person or from a column of an earlier step. This only runs the steps and hands back their
rows: joining them and working out an answer is for whoever asks. `cg-check-queries` runs every
file's examples. `--record` writes the rows with the revision they came from, so that a reader of
the form can be tested while the graph moves on. Read-only.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from neo4j import READ_ACCESS, GraphDatabase, Query

from . import settings

FOLDER = Path(__file__).resolve().parents[4] / "questions" / "in-steps"
NEEDED = {"id", "ask", "goal", "project", "examples", "inputs", "step"}
STEP_NEEDED = {"id", "ask", "inputs", "cypher", "nodes", "limits"}
STEP_KEYS = STEP_NEEDED | {"links", "part"}
# Which part of the answer a step feeds, the same words in every question, so that whoever
# assembles an answer needs no code for one question
PARTS = ("subject", "reach", "shared", "members", "links", "history", "tests")

Rows = list[dict]


class StepError(ValueError):
    pass


@dataclass(frozen=True)
class Step:
    id: str
    ask: str
    part: str
    inputs: dict[str, tuple[str, ...]]  # $name -> its sources, "inputs.<name>" or "<step>.<column>"
    cypher: str
    nodes: tuple[dict, ...]
    links: tuple[dict, ...]
    limits: tuple[str, ...]

    @property
    def columns(self) -> set[str]:
        """Every column that the nodes and links name."""
        out = {n["key"] for n in self.nodes} | {ln[end] for ln in self.links for end in _ENDS}
        out |= {ln["type"]["column"] for ln in self.links if isinstance(ln["type"], dict)}
        for part in (*self.nodes, *self.links):
            for about in part.get("about", ()):
                out |= {about} if isinstance(about, str) else set(about.values())
        return out


@dataclass(frozen=True)
class Steps:
    id: str
    ask: str
    goal: str
    project: str
    inputs: dict[str, dict]
    examples: tuple[dict, ...]
    steps: tuple[Step, ...]


_ENDS = ("from", "to")


def parse(raw: dict) -> Steps:
    """One file, checked: every input must name something that exists before the step runs."""
    name = raw.get("id", "?")

    def need(ok: bool, message: str) -> None:
        if not ok:
            raise StepError(f"{name}: {message}")

    def keys(table: dict, needed: set[str], allowed: set[str], where: str) -> None:
        need(not (gone := needed - set(table)), f"{where}: no {sorted(gone)}")
        need(not (extra := set(table) - allowed), f"{where}: unknown keys {sorted(extra)}")

    keys(raw, NEEDED, NEEDED, "file")
    for k, v in raw["inputs"].items():
        keys(v, {"ask"}, {"ask", "default"}, f"input {k}")
    need(bool(raw["examples"]), "no examples")
    steps: list[Step] = []
    known = {"inputs": set(raw["inputs"])}
    for s in raw["step"]:
        sid = s.get("id", "?")
        keys(s, STEP_NEEDED, STEP_KEYS, f"step {sid}")
        need(sid not in known, f"step {sid}: the name is used twice")
        for n in s["nodes"]:
            keys(n, {"key", "label"}, {"key", "label", "about"}, f"step {sid}, node")
        for ln in s.get("links", ()):
            keys(ln, {"from", "to", "type"}, {"from", "to", "type", "about"}, f"step {sid}, link")
        need(s.get("part", "") in ("", *PARTS), f"step {sid}: part must be one of {PARTS}")
        for ln in s.get("links", ()):
            kind = ln["type"]
            plain = isinstance(kind, str) or set(kind) == {"column"}
            need(plain, f"step {sid}: a link's type is a name, or {{ column = ... }}")
        sources = {k: (v,) if isinstance(v, str) else tuple(v) for k, v in s["inputs"].items()}
        for source in (x for xs in sources.values() for x in xs):
            where, _, column = source.partition(".")
            need(where in known, f"step {sid}: input {source} is not from an earlier step")
            need(column in known[where], f"step {sid}: input {source} names no such column")
        for k, xs in sources.items():
            one = len(xs) == 1 or not any(x.startswith("inputs.") for x in xs)
            need(one, f"step {sid}: input {k} mixes the person's input with a column")
        used = set(re.findall(r"\$(\w+)", s["cypher"])) - {"project"}
        need(used == set(sources), f"step {sid}: Cypher uses {sorted(used)}, not its inputs")
        step = Step(
            sid,
            s["ask"],
            s.get("part", ""),
            sources,
            s["cypher"],
            tuple(s["nodes"]),
            tuple(s.get("links", ())),
            tuple(s["limits"]),
        )
        known[sid] = step.columns
        steps.append(step)
    out = Steps(
        name,
        raw["ask"],
        raw["goal"],
        raw["project"],
        raw["inputs"],
        tuple(raw["examples"]),
        tuple(steps),
    )
    for example in out.examples:
        given(out, example)
    return out


def read(folder: Path = FOLDER) -> list[Steps]:
    out = [parse(tomllib.loads(f.read_text())) for f in sorted(folder.glob("*.toml"))]
    ids = [q.id for q in out]
    if twice := {i for i in ids if ids.count(i) > 1}:
        raise StepError(f"ids used twice: {sorted(twice)}")
    return out


def given(q: Steps, values: dict) -> dict:
    """What the person gave, with the defaults filled in."""
    if extra := set(values) - set(q.inputs):
        raise StepError(f"{q.id}: no such input {sorted(extra)}")
    out = {k: values.get(k, v.get("default")) for k, v in q.inputs.items()}
    if gone := sorted(k for k, v in out.items() if v is None):
        raise StepError(f"{q.id}: give {gone}")
    return out


def run(q: Steps, values: dict, ask: Callable[[str, dict], tuple[list[str], Rows]]) -> dict:
    """Each step's rows, in order. `ask` runs one query: (Cypher, parameters) -> (columns, rows)."""
    start = given(q, values)
    found: dict[str, Rows] = {}
    for step in q.steps:
        params: dict = {"project": q.project}
        for name, sources in step.inputs.items():
            if sources[0].startswith("inputs."):
                params[name] = start[sources[0].removeprefix("inputs.")]
                continue
            pairs = [s.split(".", 1) for s in sources]
            column = [row[col] for sid, col in pairs for row in found[sid]]
            params[name] = list(dict.fromkeys(v for v in column if v is not None))
        columns, rows = ask(step.cypher, params)
        if set(columns) != step.columns:
            odd = sorted(set(columns) ^ step.columns)
            raise StepError(f"{q.id}, step {step.id}: returned and described differ in {odd}")
        found[step.id] = rows
    return found


def asker(session, timeout: float = 120) -> Callable[[str, dict], tuple[list[str], Rows]]:
    def ask(cypher: str, params: dict) -> tuple[list[str], Rows]:
        result = session.run(Query(cypher, timeout=timeout), params)
        return list(result.keys()), result.data()

    return ask


def check(q: Steps, session, timeout: float = 120) -> tuple[bool, str]:
    """Run the examples. The first step must find each; every step must find something in one."""
    empty = {s.id for s in q.steps}
    try:
        for example in q.examples:
            found = run(q, example, asker(session, timeout))
            if not found[q.steps[0].id]:
                return False, f"{example}: the first step finds nothing"
            empty -= {sid for sid, rows in found.items() if rows}
    except Exception as exc:  # report and go on with the next question
        return False, f"{type(exc).__name__}: {str(exc)[:200]}"
    if empty:
        return False, f"no example finds anything in {sorted(empty)}"
    return True, f"{len(q.steps)} steps, {len(q.examples)} examples"


def as_json(record: dict) -> str:
    """JSON with one row per line, so that a new recording can be read as a diff."""
    steps = ",\n".join(
        f"  {json.dumps(sid)}: ["
        + ",".join("\n   " + json.dumps(row, ensure_ascii=False) for row in rows)
        + ("\n  ]" if rows else "]")
        for sid, rows in record["steps"].items()
    )
    head = {k: v for k, v in record.items() if k != "steps"}
    lines = [f" {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}," for k, v in head.items()]
    return "\n".join(["{", *lines, ' "steps": {', steps, " }", "}"]) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("id", help="the question")
    ap.add_argument("values", nargs="*", metavar="name=value", help="its inputs")
    ap.add_argument("--record", type=Path, metavar="FILE", help="write the rows here")
    settings.add_arguments(ap, "--db")
    a = ap.parse_args(argv)
    q = next((q for q in read() if q.id == a.id), None)
    if q is None:
        sys.exit(f"no such question: {a.id}")
    values: dict = {}
    for pair in a.values:
        k, eq, v = pair.partition("=")
        if not eq:
            sys.exit(f"not name=value: {pair}")
        number = isinstance(q.inputs.get(k, {}).get("default"), int)
        values[k] = int(v) if number else v
    conn = settings.resolve(a.uri, a.database)
    with GraphDatabase.driver(conn.uri, auth=conn.credentials()) as driver:
        with driver.session(database=conn.database, default_access_mode=READ_ACCESS) as s:
            revs = s.run("MATCH (r:Run {project: $p}) RETURN r.rev", p=q.project).value()
            if not revs:
                sys.exit(f"{q.project} is not loaded")
            try:
                found = run(q, values, asker(s))
            except StepError as exc:
                sys.exit(str(exc))
    record = {
        "question": q.id,
        "project": q.project,
        "revision": revs[0],
        "inputs": given(q, values),
        "steps": found,
    }
    if a.record:
        a.record.parent.mkdir(parents=True, exist_ok=True)
        a.record.write_text(as_json(record))
        for sid, rows in found.items():
            print(f"{len(rows):>5} rows  {sid}")
    else:
        print(as_json(record), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
