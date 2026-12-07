"""Pilot job: what directly mutates FreeCAD's dependency graph? (llm-jobs plan, step 1)

Reads the graph (read transactions only) and the FreeCAD checkout at the loaded revision,
builds one small context pack per target, asks an OpenAI-compatible endpoint ($LLM_URL), checks
the answer, and appends one record per target to a run directory. Resumable: targets already in
records.jsonl are skipped. See README.md.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import date
from pathlib import Path

from codegraph_schema.projects import load_project
from codegraph_store.settings import resolve
from neo4j import GraphDatabase

HERE = Path(__file__).parent
PROMPT_FILE = HERE / "prompt-v3.md"  # the current version; --prompt picks another
KIND_OF = {  # mutation primitive -> the kind of change it makes
    "App::DocumentObject::touch": "recompute-state",
    "App::DocumentObject::purgeTouched": "recompute-state",
    "App::DocumentObject::enforceRecompute": "recompute-state",
    "App::Document::addObject": "objects",
    "App::Document::removeObject": "objects",
    "App::Document::breakDependency": "links",
    "App::PropertyLink::setValue": "links",
    "App::PropertyLinkList::setValues": "links",
}
PRIMITIVES = list(KIND_OF)
KINDS = {"objects", "links", "recompute-state"}

TARGETS = """
MATCH (p:Function {project: 'freecad'}) WHERE p.qname IN $primitives
MATCH (c:Function)-[:CALLS]->(p)
WHERE c.file STARTS WITH 'src/App/' AND NOT coalesce(c.test, false)
WITH DISTINCT c
OPTIONAL MATCH (k:Class)-[:CONTAINS]->(c)
RETURN c.uid AS uid, c.qname AS qname, c.sig AS sig, c.file AS file, c.line AS line,
       c.end AS end, k.qname AS cls
ORDER BY c.file, c.line
"""

CALLEES = """
MATCH (c:Function {uid: $uid})-[r:CALLS]->(f:Function)
WITH f, r, f.qname IN $primitives AS primitive
OPTIONAL MATCH path = (f)-[:CALLS*1..2]->(p:Function {project: 'freecad'})
WHERE p.qname IN $primitives
WITH f, r, primitive, collect(DISTINCT p.qname) AS reached
RETURN f.qname AS qname, f.file AS file, f.line AS line, r.sites AS sites, primitive,
       size(reached) > 0 AS reaches, reached
ORDER BY primitive DESC, reaches DESC, f.qname
LIMIT 40
"""


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def loaded_revision(session) -> str:
    rec = session.run("MATCH (r:Run {project: 'freecad'}) RETURN r.rev AS rev").single()
    if rec is None:
        sys.exit("no :Run node for project freecad")
    return rec["rev"]


def check_checkout(root: Path, rev: str) -> None:
    want = rev.rsplit("-g", 1)[-1]

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(root), *args], capture_output=True, text=True, check=True
        ).stdout.strip()

    head = git("rev-parse", "HEAD")
    dirty = git("status", "--porcelain", "--untracked-files=no")
    if not head.startswith(want) or dirty:
        sys.exit(f"{root} is at {head[:12]}{' (modified)' if dirty else ''}; the graph is {rev}")


def excerpt(root: Path, file: str, start: int, end: int) -> str:
    lines = (root / file).read_text(errors="replace").splitlines()
    return "\n".join(f"{n:5d}  {lines[n - 1]}" for n in range(start, min(end, len(lines)) + 1))


def pack(t: dict, callees: list[dict], source: str) -> str:
    out = [
        f"Target: {t['qname']}",
        f"Signature: {t['sig'] or '?'}",
        f"Class: {t['cls'] or '-'}",
        f"Location: {t['file']}:{t['line']}-{t['end']}",
        "",
        "Source (line numbers are the file's):",
        "```cpp",
        source,
        "```",
        "",
        "Project functions it calls",
        "(P = mutation primitive, R = reaches a primitive within 2 calls, -> its kind):",
    ]
    for c in callees:
        mark = "P" if c["primitive"] else ("R" if c["reaches"] else "-")
        site = ", ".join((c["sites"] or [])[:3])
        line = f"  [{mark}] {c['qname']}  (calls at {site or '?'}"
        if c["reaches"] and not c["primitive"]:
            line += "; reaches " + ", ".join(f"{q} -> {KIND_OF[q]}" for q in sorted(c["reached"]))
        out.append(line + ")")
    if not callees:
        out.append("  (none recorded)")
    return "\n".join(out)


def ask(url: str, model: str, system: str, user: str, max_tokens: int) -> dict:
    body = json.dumps(
        {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "max_tokens": max_tokens,
        }
    ).encode()
    req = urllib.request.Request(
        f"{url.rstrip('/')}/v1/chat/completions",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=1800) as r:
        reply = json.load(r)
    reply["_wall_s"] = round(time.time() - t0, 1)
    return reply


def parse(content: str) -> dict | None:
    """The last JSON object in the answer."""
    dec = json.JSONDecoder()
    for i in reversed([m.start() for m in re.finditer(r"\{", content)]):
        try:
            obj, _ = dec.raw_decode(content, i)
        except ValueError:
            continue
        if isinstance(obj, dict) and "directness" in obj:
            return obj
    return None


def check(answer: dict | None, t: dict) -> list[str]:
    if answer is None:
        return ["no_json"]
    problems = []
    if not set(answer.get("mutates") or []) | set(answer.get("mutates_via") or []) <= KINDS:
        problems.append("bad_kind")
    if answer.get("directness") not in {"direct", "indirect", "none"}:
        problems.append("bad_directness")
    for ev in answer.get("evidence") or []:
        m = re.match(r"(.+?):(\d+)(?::\d+)?$", str(ev))  # file:line, or file:line:col
        if not m or m[1] != t["file"] or not t["line"] <= int(m[2]) <= t["end"]:
            problems.append("invalid_evidence")
            break
    return problems


def finished(records: list[dict]) -> set[str]:
    """Targets a resumed run skips: answered, or retried and left for the next tier.

    Records are appended, so a target can appear more than once; its last record counts.
    Records without an answer from before the retry existed are run again.
    """
    last = {r["uid"]: r for r in records}
    return {u for u, r in last.items() if r["answer"] is not None or r.get("escalate")}


def only(path: Path | None, targets: list[dict]) -> list[dict]:
    """The targets whose uids the file lists (all targets without a file)."""
    if path is None:
        return targets
    want = {
        line.split()[0]
        for line in path.read_text().splitlines()
        if line.strip()[:1] not in ("", "#")
    }
    missing = want - {t["uid"] for t in targets}
    if missing:
        sys.exit(f"{path}: {len(missing)} uids are not targets, e.g. {sorted(missing)[0]}")
    return [t for t in targets if t["uid"] in want]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--limit", type=int, default=0, help="at most this many new targets")
    ap.add_argument("--out", type=Path, default=None, help="run directory")
    ap.add_argument("--max-tokens", type=int, default=6000)
    ap.add_argument(
        "--ctx",
        type=int,
        default=int(os.environ.get("LLM_CTX", 0)),
        help="the server's context size ($LLM_CTX); caps the retry's token budget",
    )
    ap.add_argument("--prompt", default=PROMPT_FILE.name, help="prompt file in this folder")
    ap.add_argument("--only", type=Path, help="file of target uids (one per line) to run alone")
    ap.add_argument(
        "--model",
        default=os.environ.get("LLM_MODEL"),
        help="model name to request ($LLM_MODEL; default: the endpoint's first listed model)",
    )
    args = ap.parse_args()

    url = os.environ.get("LLM_URL") or sys.exit("set LLM_URL (an OpenAI-compatible endpoint)")
    root = load_project("freecad").root
    out = args.out or Path.home() / ".cache/codegraph/llm-runs" / f"{date.today()}-dag-mutation"
    out.mkdir(parents=True, exist_ok=True)
    records = out / "records.jsonl"
    old = []
    if records.exists():
        old = [json.loads(line) for line in records.read_text().splitlines() if line]
    done = finished(old)

    prompt_file = HERE / args.prompt
    prompt = prompt_file.read_text()
    system = prompt.split("\n## User\n")[0]
    with urllib.request.urlopen(f"{url.rstrip('/')}/v1/models", timeout=30) as r:
        listed = [m["id"] for m in json.load(r)["data"]]
    model = args.model or listed[0]
    if model not in listed:
        sys.exit(f"model {model!r} is not served at {url} (it lists {', '.join(listed)})")
    others = {r["provenance"]["model"] for r in old} - {model}
    if others:
        sys.exit(f"{records} holds records of {', '.join(sorted(others))}; use --out for {model}")
    prompts = {r["provenance"]["prompt_sha"] for r in old} - {sha(prompt)}
    if prompts:
        sys.exit(f"{records} holds records of another prompt version; give {args.prompt} --out")

    s = resolve()
    drv = GraphDatabase.driver(s.uri, auth=s.credentials())
    with drv.session(database=s.database, default_access_mode="READ") as ses:
        rev = loaded_revision(ses)
        check_checkout(root, rev)
        targets = only(args.only, [dict(r) for r in ses.run(TARGETS, primitives=PRIMITIVES)])
        todo = [t for t in targets if t["uid"] not in done]
        if args.limit:
            todo = todo[: args.limit]
        print(f"{len(targets)} targets, {len(done)} done, {len(todo)} to run -> {records}")
        for i, t in enumerate(todo, 1):
            callees = [dict(r) for r in ses.run(CALLEES, uid=t["uid"], primitives=PRIMITIVES)]
            p = pack(t, callees, excerpt(root, t["file"], t["line"], t["end"]))
            user = prompt.split("\n## User\n")[1].replace("{pack}", p)
            reply = ask(url, model, system, user, args.max_tokens)
            msg = reply["choices"][0]["message"]
            answer = parse(msg.get("content") or "")
            attempts, budget, first = 1, args.max_tokens, None
            if answer is None:  # one retry with twice the budget, within the context
                budget = 2 * args.max_tokens
                if args.ctx:
                    used = reply.get("usage", {}).get("prompt_tokens") or 0
                    budget = min(budget, args.ctx - used - 256)
                if budget > args.max_tokens:
                    first = {
                        "finish": reply["choices"][0].get("finish_reason"),
                        "completion_tokens": reply.get("usage", {}).get("completion_tokens"),
                        "wall_s": reply["_wall_s"],
                    }
                    reply = ask(url, model, system, user, budget)
                    msg = reply["choices"][0]["message"]
                    answer = parse(msg.get("content") or "")
                    attempts = 2
                else:
                    budget = args.max_tokens
            problems = check(answer, t)
            usage, timings = reply.get("usage", {}), reply.get("timings", {})
            rec = {
                "uid": t["uid"],
                "qname": t["qname"],
                "file": t["file"],
                "line": t["line"],
                "end": t["end"],
                "answer": answer,
                "problems": problems,
                "escalate": answer is None,  # no answer after the retry: for the next tier
                "review": None,
                "provenance": {
                    "job": "dag-mutation",
                    "prompt": prompt_file.name,
                    "prompt_sha": sha(prompt),
                    "pack_sha": sha(p),
                    "project": "freecad",
                    "revision": rev,
                    "model": model,
                    "finish": reply["choices"][0].get("finish_reason"),
                    "max_tokens": budget,
                    "attempts": attempts,
                },
                "metrics": {
                    "first_attempt": first,
                    "prompt_tokens": usage.get("prompt_tokens"),
                    "completion_tokens": usage.get("completion_tokens"),
                    "prompt_tok_s": round(timings.get("prompt_per_second", 0), 1),
                    "gen_tok_s": round(timings.get("predicted_per_second", 0), 1),
                    "wall_s": reply["_wall_s"],
                },
                "raw": msg.get("content"),
                "reasoning_chars": len(msg.get("reasoning_content") or msg.get("reasoning") or ""),
            }
            with records.open("a") as f:
                f.write(json.dumps(rec) + "\n")
            verdict = answer and f"{answer.get('directness')} {answer.get('mutates')}"
            if attempts > 1:
                verdict = f"{verdict} (retried at {budget} tokens)"
            print(
                f"[{i}/{len(todo)}] {t['qname']}: {verdict} {problems or ''} "
                f"({rec['metrics']['prompt_tokens']}+{rec['metrics']['completion_tokens']} tok, "
                f"{reply['_wall_s']} s)",
                flush=True,
            )
    drv.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
