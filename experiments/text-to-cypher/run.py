"""Can a model find the query? Ask it the questions of `questions/` in plain words and score the
answers its own Cypher gives (README.md).

    export LLM_URL=http://127.0.0.1:8080          # an OpenAI-compatible server
    uv run python experiments/text-to-cypher/run.py --context guide --out DIR [ID ...]
    uv run python experiments/text-to-cypher/run.py --report DIR [DIR ...]

Read-only: the session is read-only, and a query that loads files, calls a procedure or runs past
the time limit is refused. One record per question in DIR/records.jsonl; a second run goes on
where the first stopped.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

from codegraph_schema import projects
from codegraph_store import settings
from codegraph_store.questions import Question, normal, read, search
from neo4j import READ_ACCESS, GraphDatabase

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
CONTEXTS = ("names", "guide", "starters")
ROWS = 20_000  # more than any right answer; a runaway query is cut here
REFUSED = re.compile(r"\bLOAD\s+CSV\b|\bCALL\s+[a-z]|\b(?:apoc|dbms|gds|genai)\.", re.I)
CANNOT = re.compile(r"^\W*CANNOT\b[\W_]*(.*)", re.M)
FENCE = re.compile(r"```(?:cypher)?\s*\n(.*?)```", re.S | re.I)

SYSTEM = """You answer questions about source code by writing one Cypher query (Neo4j 5) against a \
graph of the code. You cannot see the code, only the graph.

- Return exactly one column, one value per row (UNWIND lists), in the form the question asks for.
- `$project` is set to the question's project. No LIMIT: the whole answer is wanted.
- Only MATCH / WHERE / WITH / UNWIND / RETURN and the like: no CALL, no procedures, no writes.
- End your reply with the query in one ```cypher block.
- If the graph does not hold what is needed, do not guess: reply with one line
  CANNOT: <the missing fact>

What is in the graph:

"""


def names(session) -> str:
    """What a bare schema tool shows: labels, relationships and their property names, no meaning."""
    nodes, rels = defaultdict(set), defaultdict(set)
    ours = "NOT any(l IN labels(n) WHERE l STARTS WITH 'Kg' OR l STARTS WITH '_')"
    for label in session.run("CALL db.labels()").value():
        if label.startswith(("Kg", "_")):
            continue
        q = f"MATCH (n:`{label}`) WITH n LIMIT 2000 UNWIND keys(n) AS k RETURN DISTINCT k"
        nodes[label].update(session.run(q).value())
    for rel in session.run("CALL db.relationshipTypes()").value():
        q = (
            f"MATCH (n)-[r:`{rel}`]->(m) WHERE {ours} WITH n, r, m LIMIT 5000 "
            "RETURN DISTINCT labels(n) AS a, labels(m) AS b, keys(r) AS k"
        )
        for a, b, k in session.run(q).values():
            rels[rel].add((":".join(a), ":".join(b), tuple(sorted(k))))
    out = ["Labels and their properties:"]
    out += [f"  :{n} {{{', '.join(sorted(p))}}}" for n, p in sorted(nodes.items()) if p]
    out.append("Relationships (from, to) and their properties:")
    for rel, ends in sorted(rels.items()):
        pairs = sorted({f"(:{a})->(:{b})" for a, b, _ in ends})
        props = sorted({x for *_, k in ends for x in k})
        if pairs:
            out.append(f"  [:{rel} {{{', '.join(props)}}}] " + " ".join(pairs[:12]))
    return "\n".join(out)


def context(kind: str, session, guide: Path) -> str:
    if kind == "names":
        return names(session)
    text = guide.read_text()
    if kind == "starters":
        files = sorted((REPO / "queries/starter").glob("*.cypher"))
        text += "\n\n# Starter queries\n\n" + "\n\n".join(f.read_text().strip() for f in files)
    return text


def query_of(reply: str) -> tuple[str, str]:
    """(query, why not): the last Cypher block, or the reason given for not answering."""
    if blocks := FENCE.findall(reply):
        return blocks[-1].strip().rstrip(";"), ""
    if m := CANNOT.search(reply):
        return "", m[1].strip() or "no reason given"
    return "", ""


def run_query(session, cypher: str, project: str, timeout: float = 60) -> tuple[set[str], str]:
    """(values, problem). The problem is worded for the model."""
    if REFUSED.search(cypher):
        return set(), "not allowed: LOAD CSV, CALL and procedures are refused"
    try:
        with session.begin_transaction(timeout=timeout) as tx:
            result = tx.run(cypher, project=project)
            if len(result.keys()) != 1:
                return set(), f"return exactly one column, not {len(result.keys())}"
            rows = [r[0] for r in result.fetch(ROWS + 1)]
    except Exception as exc:
        return set(), f"{type(exc).__name__}: {str(exc)[:400]}"
    if len(rows) > ROWS:
        return set(), f"more than {ROWS} rows: the query is not bound to the question"
    flat = [v for r in rows for v in (r if isinstance(r, list) else [r])]
    return normal(flat), ""


def verdict(right: set[str], given: set[str], *, cannot: bool, problem: str) -> tuple:
    """(word, recall, precision)"""
    if cannot:
        return "refused", 0.0, 0.0
    if problem:
        return "failed", 0.0, 0.0
    both = len(right & given)
    recall = both / len(right) if right else float(not given)
    precision = both / len(given) if given else float(not right)
    if recall == precision == 1:
        return "right", 1.0, 1.0
    if not given:
        return "empty", recall, precision
    word = "close" if min(recall, precision) >= 0.8 else "part" if both else "wrong"
    return word, round(recall, 3), round(precision, 3)


def ask(url: str, model: str, messages: list[dict], max_tokens: int, think: bool) -> dict:
    body = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": 0,
        "chat_template_kwargs": {"enable_thinking": think},
    }
    req = urllib.request.Request(
        f"{url.rstrip('/')}/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=1800) as r:
        return json.load(r)


def answer(q: Question, right: set[str], system: str, session, talk, tries: int) -> dict:
    """Ask, run, and hand back an error or an empty result, up to `tries` queries."""
    prompt = f"Project: {q.project}\nQuestion: {q.ask}\nOne value per row, each: {q.shape}"
    messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
    steps, t0 = [], time.time()
    for _ in range(tries):
        reply = talk(messages)
        choice, usage = reply["choices"][0], reply.get("usage", {})
        text = choice["message"].get("content") or ""
        cypher, cannot = query_of(text)
        given, problem = set(), ""
        if cypher:
            given, problem = run_query(session, cypher, q.project)
        elif not cannot:
            problem = "no ```cypher block in the reply"
        word, recall, precision = verdict(right, given, cannot=bool(cannot), problem=problem)
        steps.append(
            {
                "verdict": word,
                "recall": recall,
                "precision": precision,
                "given": len(given),
                "cypher": cypher,
                "cannot": cannot,
                "problem": problem,
                "wrong": sorted(given - right)[:10],
                "missing": sorted(right - given)[:10],
                "finish": choice.get("finish_reason"),
                "tokens_in": usage.get("prompt_tokens"),
                "tokens_out": usage.get("completion_tokens"),
            }
        )
        if cannot or (given and not problem):
            break
        back = problem or (
            "The query runs but gives no rows. A wrong name or direction gives no error: check "
            "both. If the query is right and the graph does not hold the fact, reply CANNOT."
        )
        messages += [{"role": "assistant", "content": text}, {"role": "user", "content": back}]
    return {
        "id": q.id,
        "project": q.project,
        "gap": bool(q.gap),
        "right": len(right),
        "first": steps[0]["verdict"],
        **{k: steps[-1][k] for k in ("verdict", "recall", "precision", "given")},
        "seconds": round(time.time() - t0, 1),
        "steps": steps,
    }


def records(folder: Path) -> list[dict]:
    f = folder / "records.jsonl"
    return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []


def report(folders: list[Path]) -> None:
    order = ("right", "close", "part", "wrong", "empty", "refused", "failed")
    table = {}
    for folder in folders:
        recs = records(folder)
        table[folder.name] = {r["id"]: r for r in recs}
        for gap, title in ((False, "the graph can answer"), (True, "known gaps")):
            some = [r for r in recs if r["gap"] is gap]
            for when in ("first", "verdict"):
                c = Counter(r[when] for r in some)
                label = "first try" if when == "first" else "in the end"
                words = ", ".join(f"{c[w]} {w}" for w in order if c[w])
                print(f"{folder.name:<24} {title} ({len(some)}), {label}: {words}")
        out = sum(s["tokens_out"] or 0 for r in recs for s in r["steps"])
        secs = sum(r["seconds"] for r in recs)
        print(f"{folder.name:<24} {secs / 60:.0f} min, {out} tokens written\n")
    ids = list(dict.fromkeys(i for t in table.values() for i in t))
    print(f"{'':<42}" + "".join(f"{n:<24}" for n in table))
    for i in ids:
        cells = []
        for t in table.values():
            r = t.get(i)
            cell = f"{r['verdict']} {r['recall']:.0%}/{r['precision']:.0%}" if r else "-"
            cells.append(f"{cell:<24}")
        gap = any(t[i]["gap"] for t in table.values() if i in t)
        print(f"{('* ' if gap else '  ') + i:<42}" + "".join(cells))
    print("* a known gap of the graph; recall/precision")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("ids", nargs="*", help="only these questions")
    ap.add_argument("--context", choices=CONTEXTS, default="guide")
    ap.add_argument("--guide", type=Path, default=REPO / "docs/schema-guide.md")
    ap.add_argument("--questions", type=Path, default=REPO / "questions", help="folder")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--report", type=Path, nargs="+", metavar="DIR")
    ap.add_argument("--model", default=os.environ.get("LLM_MODEL", ""))
    ap.add_argument("--think", action="store_true", help="let the model think before it answers")
    ap.add_argument("--max-tokens", type=int, default=0, help="default 2000, 12000 with --think")
    ap.add_argument("--tries", type=int, default=3)
    settings.add_arguments(ap, "--db")
    a = ap.parse_args()
    if a.report:
        report(a.report)
        return 0
    url = os.environ.get("LLM_URL") or sys.exit("set LLM_URL (an OpenAI-compatible endpoint)")
    out = a.out or sys.exit("give --out")
    if not a.model:
        with urllib.request.urlopen(f"{url.rstrip('/')}/v1/models", timeout=20) as r:
            a.model = json.load(r)["data"][0]["id"]
    limit = a.max_tokens or (12_000 if a.think else 2000)

    questions = [q for q in read(a.questions) if not a.ids or q.id in a.ids]
    conn = settings.resolve(a.uri, a.database)
    quiet = {"notifications_min_severity": "OFF"}
    with (
        GraphDatabase.driver(conn.uri, auth=conn.credentials(), **quiet) as driver,
        driver.session(database=conn.database, default_access_mode=READ_ACCESS) as s,
    ):
        runs = s.run("MATCH (r:Run) WHERE r.project IS NOT NULL RETURN r.project, r.rev")
        revs = {p: rev for p, rev in runs.values()}
        system = SYSTEM + context(a.context, s, a.guide)
        setup = {
            "model": a.model,
            "context": a.context,
            "questions": a.questions.name,
            "think": a.think,
            "tries": a.tries,
            "max_tokens": limit,
            "system_sha": hashlib.sha256(system.encode()).hexdigest()[:12],
            "revisions": revs,
        }
        out.mkdir(parents=True, exist_ok=True)
        was = out / "setup.json"
        if was.exists() and json.loads(was.read_text()) != setup:
            sys.exit(f"{out} holds a run with another setup; give another --out")
        was.write_text(json.dumps(setup, indent=1) + "\n")
        (out / "system.txt").write_text(system)
        done = {r["id"] for r in records(out)}
        for q in questions:
            if q.id in done or q.project not in revs:
                continue
            if q.text:
                name = q.text.project or q.project
                right = search(q.text, projects.load_project(name).root, revs[name])
            else:
                right = set(q.expect or ())
            rec = answer(
                q, right, system, s, lambda m: ask(url, a.model, m, limit, a.think), a.tries
            )
            with (out / "records.jsonl").open("a") as f:
                f.write(json.dumps(rec) + "\n")
            print(
                f"{rec['verdict']:<8} {rec['recall']:4.0%} {rec['precision']:4.0%} "
                f"{len(rec['steps'])} tries {rec['seconds']:6.1f} s  {q.id}",
                flush=True,
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
