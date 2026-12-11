"""Static answer to the dag-mutation pilot's question, with no model (boundaries plan, step 7).

The pilot (experiments/llm-pilot-dag) asks models, for 58 FreeCAD functions that call a
mutation primitive: which kinds of change does the body make (`mutates`), which only through
callees (`mutates_via`), `directness`, and whether a change happens on every valid path
(`conditional`). This script answers the same fields from facts alone:

- `mutates`: the kinds of the primitives the body calls (the graph's CALLS), minus calls the
  rules below discount;
- `mutates_via`: kinds that callees reach within two calls (the graph), not already in
  `mutates`;
- `directness`: direct when `mutates` is non-empty; `none` for constructors and destructors
  (the object is not in a document yet: the pilot's rule);
- `conditional`: libclang's syntax tree of the function: `always` when executing the body is
  sure to call a primitive on every valid path (``analyse``; README.md lists the rules).

    uv run python experiments/static-dag/classify.py [--ref <run dir>]

Reads the graph (read only) and the FreeCAD checkout, which must be at the loaded revision.
Writes records like the pilot's to ~/.cache/codegraph/llm-runs/<date>-dag-mutation-static/,
then scores every field against the reference runs (default: each model's prompt-v4 run).
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
from collections import Counter
from datetime import date
from pathlib import Path

import clang.cindex as ci
from codegraph_extract_cpp.toolchain import Toolchain, load_compile_db
from codegraph_store.settings import resolve
from neo4j import GraphDatabase

sys.path.insert(0, str(Path(__file__).parents[1] / "llm-pilot-dag"))
from run import KIND_OF  # noqa: E402  the pilot's primitives, so both answer one question

K = ci.CursorKind
RUNS = Path("~/.cache/codegraph/llm-runs").expanduser()
REFS = {
    "opus": "2026-12-08-dag-mutation-claude-opus-5-5-prompt-v4",
    "sonnet": "2026-12-08-dag-mutation-claude-sonnet-5-5-prompt-v4",
    "haiku": "2026-12-08-dag-mutation-claude-haiku-5-5-prompt-v4",
    "flash": "2026-12-08-dag-mutation-flash-next-prompt-v4",
    "9b": "2026-12-08-dag-mutation-qwen3.5-9b-prompt-v4",
}
GUARD = re.compile(
    r"(^|[^=!<>])!\s*\w|nullptr|NULL|==\s*0\b|isValid|isAttachedToDocument|getDocument\(\)\s*!=|empty\(\)"
)

PRIMITIVES = """
MATCH (p:Function {project: 'freecad'}) WHERE p.qname IN $primitives
RETURN p.usr AS usr, p.qname AS qname
"""
REACHED = """
MATCH (c:Function {uid: $uid})-[:CALLS]->(f:Function)
WHERE NOT f.qname IN $primitives
MATCH (f)-[:CALLS*0..1]->(:Function)-[:CALLS]->(p:Function {project: 'freecad'})
WHERE p.qname IN $primitives
RETURN DISTINCT p.qname AS qname
"""


def load_answers(path: Path) -> dict[str, dict]:
    out = {}
    for line in path.read_text().splitlines():
        r = json.loads(line)
        a = r.get("answer")
        if isinstance(a, str):
            a = ast.literal_eval(a)
        if a:
            out[r["uid"]] = {**r, "answer": a}
    return out


def _text(c) -> str:
    return " ".join(t.spelling for t in c.get_tokens())


def _is_guard(if_stmt, params: set[str]) -> bool:
    """`if (!obj) return;`: a test of an argument (or the object's own attachment)."""
    cond = next(iter(if_stmt.get_children()), None)
    if cond is None:
        return False
    text = _text(cond)
    names = set(re.findall(r"[A-Za-z_]\w*", text))
    return bool(GUARD.search(text)) and bool(names & (params | {"this", "getDocument", "pcObject"}))


def analyse(fn, prim_usrs: dict[str, str]) -> dict:
    """Primitive calls in a function body, and whether one runs on every valid path.

    ``must(node)``: executing ``node`` is sure to call a primitive (or to throw: invalid input).
    A compound statement must when a statement in it must before any statement that may
    return early (argument checks excepted); an ``if`` must when its condition does, or when
    both branches do; loops, ``switch``, ``catch``, lambdas and the right of ``&&`` / ``||`` /
    ``?:`` never must, except through the part that always runs (a condition, a ``try`` body).
    """
    params = {a.spelling for a in fn.get_arguments() if a.spelling}
    body = next((c for c in fn.get_children() if c.kind == K.COMPOUND_STMT), None)
    calls = []

    def collect(c):
        if c.kind == K.CALL_EXPR and c.referenced is not None:
            usr = c.referenced.get_usr()
            if usr in prim_usrs:
                calls.append((c.location.line, prim_usrs[usr]))
        for ch in c.get_children():
            collect(ch)

    def returns_early(c) -> bool:
        if c.kind == K.RETURN_STMT:
            return True
        if c.kind == K.LAMBDA_EXPR:
            return False
        if c.kind == K.IF_STMT and _is_guard(c, params):
            return False
        return any(returns_early(ch) for ch in c.get_children())

    def must(c) -> bool:
        kids = list(c.get_children())
        if (
            c.kind == K.CALL_EXPR
            and c.referenced is not None
            and c.referenced.get_usr() in prim_usrs
        ):
            return True
        if c.kind == K.CXX_THROW_EXPR:
            return True
        if c.kind == K.COMPOUND_STMT:
            return must_seq(kids)
        if c.kind == K.IF_STMT:
            cond, then = kids[0], kids[1] if len(kids) > 1 else None
            other = kids[2] if len(kids) > 2 else None
            if must(cond):
                return True
            if then is None or other is None:
                return False
            return (must(then) or error_exit(then)) and (must(other) or error_exit(other))
        if c.kind in (K.FOR_STMT, K.WHILE_STMT, K.CXX_FOR_RANGE_STMT, K.SWITCH_STMT):
            return False  # (the loop header could be checked; never needed on these targets)
        if c.kind == K.DO_STMT:
            return must(kids[0]) if kids else False
        if c.kind == K.CXX_TRY_STMT:
            return must(kids[0]) if kids else False
        if c.kind in (K.LAMBDA_EXPR, K.CXX_CATCH_STMT):
            return False
        if c.kind == K.CONDITIONAL_OPERATOR:
            return must(kids[0]) if kids else False
        if c.kind == K.BINARY_OPERATOR and any(t.spelling in ("&&", "||") for t in c.get_tokens()):
            return must(kids[0]) if kids else False
        return any(must(ch) for ch in kids)

    def exits(c) -> bool:
        """Every path through ``c`` ends in a return or a throw."""
        kids = list(c.get_children())
        if c.kind in (K.RETURN_STMT, K.CXX_THROW_EXPR):
            return True
        if c.kind == K.COMPOUND_STMT:
            return any(exits(ch) for ch in kids)
        if c.kind == K.IF_STMT and len(kids) > 2:
            return exits(kids[1]) and exits(kids[2])
        if c.kind in (K.UNEXPOSED_EXPR, K.CALL_EXPR):
            return any(ch.kind == K.CXX_THROW_EXPR for ch in kids)
        return False

    py_binding = "PyObject" in fn.result_type.spelling

    def error_exit(c) -> bool:
        """A branch that throws, or reports an error to Python and leaves (``PyErr_...;
        return nullptr;``; in a binding, ``return nullptr`` is Python's error return): invalid
        input, like a throw."""
        toks = [t.spelling for t in c.get_tokens()]
        null_return = any(
            a == "return" and b in ("nullptr", "NULL", "0")
            for a, b in zip(toks, toks[1:], strict=False)
        )
        return exits(c) and (
            "throw" in toks
            or any(n.startswith("PyErr_") for n in toks)
            or (py_binding and null_return)
        )

    def must_seq(kids) -> bool:
        for i, ch in enumerate(kids):
            if must(ch):
                return True
            ks = list(ch.get_children())
            if (
                ch.kind == K.IF_STMT
                and len(ks) == 2
                and (_is_guard(ch, params) or error_exit(ks[1]))
            ):
                continue  # an argument check or an error exit: invalid input
            if ch.kind == K.IF_STMT and len(ks) == 2 and exits(ks[1]):
                # if (c) { ...; return; } rest  ==  if (c) {...} else { rest }
                then_ok = must(ks[1]) or error_exit(ks[1])
                return then_ok and must_seq(kids[i + 1 :])
            if ch.kind == K.RETURN_STMT and error_exit(ch):
                return True  # the binding's error return at the end: invalid input
            if returns_early(ch):
                return False
        return False

    if body is not None:
        collect(body)
    always = bool(calls) and must(body)
    return {"calls": calls, "always": always}


def classify(t: dict, info: dict, reached: list[str]) -> dict:
    kind = t["kind"]
    direct = sorted({KIND_OF[q] for _ln, q in info["calls"]})
    if kind in ("CONSTRUCTOR", "DESTRUCTOR"):
        return {"mutates": [], "mutates_via": [], "directness": "none", "conditional": "always"}
    via = sorted({KIND_OF[q] for q in reached} - set(direct))
    return {
        "mutates": direct,
        "mutates_via": via,
        "directness": "direct" if direct else ("indirect" if via else "none"),
        "conditional": "always" if info["always"] or not direct else "some-paths",
    }


def find_function(tu, file: str, line: int, name: str):
    best = None
    for c in tu.cursor.walk_preorder():
        if (
            c.kind
            in (K.CXX_METHOD, K.FUNCTION_DECL, K.CONSTRUCTOR, K.DESTRUCTOR, K.FUNCTION_TEMPLATE)
            and c.is_definition()
            and c.location.file
            and c.location.file.name.endswith(file)
            and c.extent.start.line <= line <= c.extent.end.line
            and c.spelling == name
        ):
            best = c
    return best


def same(a, b, k):
    if k in ("mutates", "mutates_via"):
        return sorted(a.get(k) or []) == sorted(b.get(k) or [])
    if k == "conditional" and not a.get("mutates") and not b.get("mutates"):
        return True  # the pilot's rule: conditional means nothing without a change
    return a.get(k) == b.get(k)


def score(mine: dict[str, dict], refs: dict[str, dict[str, dict]]) -> str:
    fields = ("directness", "mutates", "mutates_via", "conditional")
    lines = [
        "| Reference | n | " + " | ".join(fields) + " | dir + mutates | all but via |",
        "|---|---|" + "---|" * (len(fields) + 2),
    ]
    for name, ref in refs.items():
        both = [u for u in mine if u in ref]
        cells = [f"{sum(same(mine[u], ref[u]['answer'], k) for u in both)}" for k in fields]
        dm = sum(all(same(mine[u], ref[u]["answer"], k) for k in fields[:2]) for u in both)
        al = sum(
            all(
                same(mine[u], ref[u]["answer"], k) for k in ("directness", "mutates", "conditional")
            )
            for u in both
        )
        lines.append(f"| {name} | {len(both)} | " + " | ".join(cells) + f" | {dm} | {al} |")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=RUNS / f"{date.today()}-dag-mutation-static")
    a = ap.parse_args()
    refs = {
        k: load_answers(RUNS / d / "records.jsonl")
        for k, d in REFS.items()
        if (RUNS / d / "records.jsonl").exists()
    }
    targets = refs["opus"]
    conn = resolve(None, None)
    driver = GraphDatabase.driver(conn.uri, auth=conn.credentials())
    tc = Toolchain.for_project("freecad")
    ci.Config.set_library_file(str(tc.libclang))
    db = {e["file"]: e for e in load_compile_db(tc)}
    index = ci.Index.create()
    with driver.session(database=conn.database) as s:
        rev = s.run("MATCH (r:Run {project: 'freecad'}) RETURN r.rev AS rev").single()["rev"]
        head = subprocess.run(
            ["git", "-C", str(tc.root), "rev-parse", "--short=10", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        if not rev.endswith(head):
            sys.exit(f"FreeCAD checkout {head} is not the loaded revision {rev}")
        prims = {r["usr"]: r["qname"] for r in s.run(PRIMITIVES, primitives=list(KIND_OF))}
        kinds = {
            r["uid"]: r["kind"]
            for r in s.run(
                "MATCH (f:Function) WHERE f.uid IN $uids RETURN f.uid AS uid, f.kind AS kind",
                uids=list(targets),
            )
        }
        reached = {
            u: [r["qname"] for r in s.run(REACHED, uid=u, primitives=list(KIND_OF))]
            for u in targets
        }
    driver.close()
    a.out.mkdir(parents=True, exist_ok=True)
    tus: dict[str, ci.TranslationUnit] = {}
    mine, records = {}, []
    for uid, r in sorted(targets.items(), key=lambda kv: (kv[1]["file"], kv[1]["line"])):
        f = r["file"]
        if f not in tus:
            e = db[str(tc.root / f)] if str(tc.root / f) in db else db[f]
            tus[f] = index.parse(e["file"], args=tc.base_args() + e["args"])
        name = r["qname"].rsplit("::", 1)[-1]
        fn = find_function(tus[f], f, r["line"], name)
        if fn is None:
            print(f"not found: {r['qname']} {f}:{r['line']}")
            continue
        info = analyse(fn, prims)
        t = {"kind": kinds.get(uid, "")}
        ans = classify(t, info, reached[uid])
        mine[uid] = ans
        records.append(
            {
                "uid": uid,
                "qname": r["qname"],
                "file": f,
                "line": r["line"],
                "end": r["end"],
                "answer": ans,
                "facts": info,
                "provenance": {
                    "job": "dag-mutation",
                    "route": "static",
                    "revision": rev,
                    "tool": "experiments/static-dag",
                },
            }
        )
    (a.out / "records.jsonl").write_text("".join(json.dumps(x) + "\n" for x in records))
    table = score(mine, refs)
    (a.out / "score.md").write_text(table + "\n")
    print(f"{len(mine)} of {len(targets)} targets -> {a.out}")
    print(table)
    dis = Counter()
    for u, ans in mine.items():
        o = refs["opus"][u]["answer"]
        for k in ("directness", "mutates", "mutates_via", "conditional"):
            if not same(ans, o, k):
                dis[k] += 1
    print("disagreements with opus by field:", dict(dis))
    return 0


if __name__ == "__main__":
    sys.exit(main())
