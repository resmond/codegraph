"""Ask the graph real questions whose answers are known, and score what it says.

    uv run cg-check-answers [ID ...] [--project P] [--details] [--json FILE]

`cg-check-queries` shows that a query runs; this shows that the answer is right. The questions
are in `questions/*.toml` (format: questions/README.md). Each has the Cypher that answers it and
an answer found **without the graph**: a text search of the project's source at the loaded run's
revision, or a list checked by hand. Score per question:

    recall      how much of the right answer the graph gives
    precision   how much of what the graph gives is right

A question the graph cannot answer fully yet says why (`gap`) and what it does reach (`recall`,
`precision`: its floor). Verdicts: `ok` (right), `gap` (at its floor), `WORSE` (below it),
`better` (above it: raise the floor), `ERROR` (cannot be scored), `skip` (project not loaded, or no
fact in it has a date yet and the question is about dates: cg-history).
Exit 1 on WORSE or ERROR. Read-only.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
import tomllib
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from functools import cache
from pathlib import Path

from codegraph_schema import projects
from neo4j import READ_ACCESS, GraphDatabase, Query

from . import settings

GOALS = ("understanding", "change-planning", "integration")
GIVES = ("line", "file", "match", "function")
KEYS = {
    "id", "ask", "goal", "project", "from", "north_star", "cypher", "expect", "checked",
    "text", "gap", "recall", "precision", "answer",
}  # fmt: skip
TEXT_KEYS = {"find", "in", "not", "give", "project"}
SHAPES = {
    "line": "`path:line`, e.g. `src/App/Document.cpp:120` (path from the checkout's root)",
    "file": "a file's path from the checkout's root, e.g. `src/App/Document.cpp`",
    "function": "`path::name` of a Python function, e.g. `src/Mod/Test/TestDocument.py::setUp`",
}
SLACK = 0.02  # a floor moves with the project's code; smaller changes are not news


class QuestionError(ValueError):
    pass


@dataclass(frozen=True)
class Text:
    """The right answer as a text search (git grep -P) of one revision."""

    find: str
    paths: tuple[str, ...]
    skip: str = ""  # matching lines to leave out (the definition itself, comments)
    give: str = "line"  # line: path:line; file: path; match: group 1; function: path::name (Python)
    project: str = ""  # search another project's source than the question's


@dataclass(frozen=True)
class Question:
    id: str
    ask: str
    goal: str
    project: str
    source: str  # where the question came from
    cypher: str
    expect: frozenset[str] | None = None
    text: Text | None = None
    checked: str = ""  # how and at which revision a fixed answer was checked
    north_star: bool = False
    gap: str = ""
    recall: float = 1.0
    precision: float = 1.0
    answer: str = ""  # what one value of the answer looks like, for who must write the query

    @property
    def shape(self) -> str:
        return self.answer or SHAPES[self.text.give if self.text else "match"]


@dataclass
class Result:
    id: str
    verdict: str
    recall: float = 0.0
    precision: float = 0.0
    right: int = 0  # size of the right answer
    given: int = 0  # size of the graph's answer
    missing: list[str] = field(default_factory=list)
    wrong: list[str] = field(default_factory=list)
    note: str = ""


def parse(raw: dict) -> Question:
    """One [[question]] table, checked: a typo must not turn into a question that always passes."""
    qid = raw.get("id", "?")

    def need(ok: bool, message: str) -> None:
        if not ok:
            raise QuestionError(f"{qid}: {message}")

    need(not (extra := set(raw) - KEYS), f"unknown keys {sorted(extra)}")
    for k in ("id", "ask", "goal", "project", "from", "cypher"):
        need(bool(raw.get(k)), f"no `{k}`")
    need(raw["goal"] in GOALS, f"goal must be one of {GOALS}")
    need(("expect" in raw) != ("text" in raw), "give `expect` or `text`, not both or neither")
    need("expect" not in raw or bool(raw.get("checked")), "`expect` needs `checked`: how, where")
    floors = float(raw.get("recall", 1)), float(raw.get("precision", 1))
    need(all(0 <= f <= 1 for f in floors), "recall and precision are between 0 and 1")
    need(bool(raw.get("gap")) == (min(floors) < 1), "a floor below 1 needs a `gap`, and back")
    derived = "text" in raw and raw["text"].get("give", "line") in SHAPES
    need(derived or bool(raw.get("answer")), "no `answer`: what one value looks like, e.g. a name")
    text = None
    if "text" in raw:
        t = raw["text"]
        need(not (extra := set(t) - TEXT_KEYS), f"unknown keys in text {sorted(extra)}")
        need(bool(t.get("find")) and bool(t.get("in")), "text needs `find` and `in`")
        need(t.get("give", "line") in GIVES, f"text.give must be one of {GIVES}")
        text = Text(
            t["find"],
            tuple(t["in"]),
            t.get("not", ""),
            t.get("give", "line"),
            t.get("project", ""),
        )
    return Question(
        id=qid,
        ask=raw["ask"],
        goal=raw["goal"],
        project=raw["project"],
        source=raw["from"],
        cypher=raw["cypher"],
        expect=frozenset(raw["expect"]) if "expect" in raw else None,
        text=text,
        checked=raw.get("checked", ""),
        north_star=raw.get("north_star", False),
        gap=raw.get("gap", ""),
        recall=floors[0],
        precision=floors[1],
        answer=raw.get("answer", ""),
    )


def read(folder: Path) -> list[Question]:
    out = [
        parse(raw)
        for f in sorted(folder.glob("*.toml"))
        for raw in tomllib.loads(f.read_text()).get("question", [])
    ]
    ids = [q.id for q in out]
    if twice := {i for i in ids if ids.count(i) > 1}:
        raise QuestionError(f"ids used twice: {sorted(twice)}")
    return out


def normal(values: Iterable) -> set[str]:
    """The graph's values as text, call sites (`file:line:col`) cut to `file:line`."""
    return {re.sub(r"^(.+:\d+):\d+$", r"\1", str(v)) for v in values if v is not None}


def score(q: Question, right: set[str], given: set[str]) -> Result:
    both = len(right & given)
    recall = both / len(right) if right else 1.0
    precision = both / len(given) if given else 1.0
    if recall < q.recall - SLACK or precision < q.precision - SLACK:
        verdict = "WORSE"
    elif not q.gap:
        # SLACK is for floors only: a question without a gap is right or it is not
        verdict = "ok" if recall == precision == 1 else "WORSE"
    elif recall > q.recall + SLACK or precision > q.precision + SLACK:
        verdict = "better"
    else:
        verdict = "gap"
    return Result(
        q.id,
        verdict,
        round(recall, 3),
        round(precision, 3),
        len(right),
        len(given),
        sorted(right - given),
        sorted(given - right),
    )


# ------------------------------------------------------------------ the answer from the source


def enclosing(source: str, line: int) -> str | None:
    """Name of the innermost Python function holding a line."""
    best = None
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            if node.lineno <= line <= (node.end_lineno or node.lineno):
                if best is None or node.lineno >= best.lineno:
                    best = node
    return best.name if best else None


def _git(root: Path, *args: str, ok: tuple[int, ...] = (0,)) -> str:
    out = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    if out.returncode not in ok:
        raise QuestionError(f"git {args[0]}: {out.stderr.strip()[:200]}")
    return out.stdout


@cache
def _source(root: Path, rev: str, path: str) -> str:
    return _git(root, "show", f"{rev}:{path}")


def search(t: Text, root: Path, rev: str) -> set[str]:
    """Run the text search at `rev`. Finding nothing is an error: the pattern went stale."""
    found = _git(root, "grep", "-nIP", t.find, rev, "--", *t.paths, ok=(0, 1))
    out = set()
    for hit in found.splitlines():
        path, line, text = hit.removeprefix(f"{rev}:").split(":", 2)
        if t.skip and re.search(t.skip, text):
            continue
        if t.give == "line":
            out.add(f"{path}:{line}")
        elif t.give == "file":
            out.add(path)
        elif t.give == "match":
            out.update(m.group(1) for m in re.finditer(t.find, text))
        elif name := enclosing(_source(root, rev, path), int(line)):
            out.add(f"{path}::{name}")
    if not out:
        raise QuestionError(f"the text search finds nothing at {rev}")
    return out


# --------------------------------------------------------------------------------- the runner


DATED = "MATCH (n {project: $project}) WHERE n.since IS NOT NULL RETURN 1 LIMIT 1"


def check(q: Question, session, revs: dict[str, str], timeout: float = 120) -> Result:
    if q.project not in revs:
        return Result(q.id, "skip", note=f"{q.project} is not loaded")
    try:
        if q.text:
            name = q.text.project or q.project
            if name not in revs:
                return Result(q.id, "skip", note=f"{name} is not loaded")
            right = search(q.text, projects.load_project(name).root, revs[name])
        else:
            right = set(q.expect or ())
        if ".since" in q.cypher and not session.run(DATED, project=q.project).value():
            return Result(q.id, "skip", note=f"no dates in {q.project} (cg-history stamp)")
        rows = session.run(Query(q.cypher, timeout=timeout), project=q.project).value()
    except Exception as exc:  # report and go on with the next question
        return Result(q.id, "ERROR", note=f"{type(exc).__name__}: {str(exc)[:200]}")
    return score(q, right, normal(rows))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("ids", nargs="*", help="only these questions")
    ap.add_argument("--dir", default=str(Path(__file__).resolve().parents[4] / "questions"))
    ap.add_argument("--project", help="only questions about this project")
    ap.add_argument("--details", action="store_true", help="show what is missing and wrong")
    ap.add_argument("--json", type=Path, help="write the results here, with the revisions")
    settings.add_arguments(ap, "--db")
    a = ap.parse_args(argv)

    questions = read(Path(a.dir))
    if unknown := set(a.ids) - {q.id for q in questions}:
        sys.exit(f"no such question: {', '.join(sorted(unknown))}")
    questions = [
        q
        for q in questions
        if (not a.ids or q.id in a.ids) and (not a.project or q.project == a.project)
    ]
    if not questions:
        sys.exit(f"no questions to ask under {a.dir}")

    results = []
    conn = settings.resolve(a.uri, a.database)
    # a question may name what the graph does not have yet: no warnings about unknown names
    quiet = {"notifications_min_severity": "OFF"}
    with GraphDatabase.driver(conn.uri, auth=conn.credentials(), **quiet) as driver:
        with driver.session(database=conn.database, default_access_mode=READ_ACCESS) as s:
            runs = s.run("MATCH (r:Run) WHERE r.project IS NOT NULL RETURN r.project, r.rev")
            revs = {p: rev for p, rev in runs.values()}
            for q in questions:
                r = check(q, s, revs)
                results.append(r)
                print(
                    f"{r.verdict:<6} recall {r.recall:4.0%}  precision {r.precision:4.0%}  "
                    f"{r.right:>4} right {r.given:>4} given  {q.id}"
                    + (f"  ({r.note})" if r.note else "")
                )
                if a.details:
                    for word, values in (("missing", r.missing), ("wrong", r.wrong)):
                        for v in values[:20]:
                            print(f"         {word} {v}")
                        if len(values) > 20:
                            print(f"         {word} ... {len(values) - 20} more")

    if a.json:
        data = {"revisions": revs, "results": [asdict(r) for r in results]}
        a.json.write_text(json.dumps(data, indent=1) + "\n")
    count = {
        v: sum(r.verdict == v for r in results) for v in dict.fromkeys(r.verdict for r in results)
    }
    print(f"{len(results)} questions: " + ", ".join(f"{n} {v}" for v, n in sorted(count.items())))
    return 1 if count.get("WORSE") or count.get("ERROR") else 0


if __name__ == "__main__":
    sys.exit(main())
