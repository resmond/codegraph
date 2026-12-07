"""Claude reference run for the dag-mutation pilot (plan section 7, tier 3).

The same targets, packs and prompt as run.py, sent to Claude models through the Anthropic SDK.
Answers are constrained by a JSON schema (structured outputs), thinking depth is set by
`effort`, and the run stops at a spending cap. One run directory per model, resumable; every
record carries its cost. Credentials: `ant auth login` or ANTHROPIC_API_KEY (the SDK finds
either). Run with `uv run --with anthropic python experiments/llm-pilot-dag/claude_ref.py`.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path

import anthropic
from codegraph_schema.projects import load_project
from codegraph_store.settings import resolve
from neo4j import GraphDatabase
from run import (  # the pilot's own target query, pack and checks
    CALLEES,
    HERE,
    PRIMITIVES,
    PROMPT_FILE,
    TARGETS,
    check,
    check_checkout,
    excerpt,
    finished,
    loaded_revision,
    only,
    pack,
    sha,
)

# USD per million tokens (input, output, cache read), Claude API list prices of 2026-12-06.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-opus-5-5": (4.00, 20.00, 0.20),
}
FALLBACK_OK = {"claude-sonnet-5-5", "claude-opus-5-5"}  # server-side refusal fallbacks
SCHEMA = {
    "type": "object",
    "properties": {
        "mutates": {
            "type": "array",
            "items": {"type": "string", "enum": ["objects", "links", "recompute-state"]},
        },
        "directness": {"type": "string", "enum": ["direct", "indirect", "none"]},
        "conditional": {"type": "string", "enum": ["always", "some-paths"]},
        "summary": {"type": "string"},
        "evidence": {"type": "array", "items": {"type": "string"}},
        "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
    },
    "required": ["mutates", "directness", "conditional", "summary", "evidence", "confidence"],
    "additionalProperties": False,
}
SCHEMA_VIA = {  # prompt v3 on: kinds changed only through [R] callees
    **SCHEMA,
    "properties": {**SCHEMA["properties"], "mutates_via": SCHEMA["properties"]["mutates"]},
    "required": [*SCHEMA["required"], "mutates_via"],
}


def cost(model: str, usage) -> float:
    inp, out, cached = PRICES.get(model, PRICES["claude-opus-5-5"])
    write = getattr(usage, "cache_creation_input_tokens", 0) or 0
    read = getattr(usage, "cache_read_input_tokens", 0) or 0
    return (
        usage.input_tokens * inp + write * inp * 1.25 + read * cached + usage.output_tokens * out
    ) / 1e6


def ask(client, model: str, effort: str, max_tokens: int, system: str, user: str, schema: dict):
    kwargs = dict(
        model=model,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user}],
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
    )
    if model in FALLBACK_OK:
        kwargs.update(betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    t0 = time.time()
    msg = client.beta.messages.create(**kwargs)
    return msg, round(time.time() - t0, 1)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--models", default="claude-haiku-5-5,claude-sonnet-5-5,claude-opus-5-5")
    ap.add_argument("--effort", default="medium", choices=["low", "medium", "high", "xhigh"])
    ap.add_argument("--max-tokens", type=int, default=16000)
    ap.add_argument("--budget-usd", type=float, default=6.0, help="stop the run at this spend")
    ap.add_argument("--limit", type=int, default=0, help="at most this many new targets per model")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--prompt", default=PROMPT_FILE.name, help="prompt file in this folder")
    ap.add_argument("--only", type=Path, help="file of target uids (one per line) to run alone")
    args = ap.parse_args()

    models = [m.strip() for m in args.models.split(",") if m.strip()]
    unknown = [m for m in models if m not in PRICES]
    if unknown:
        sys.exit(f"no price for {', '.join(unknown)}; add it to PRICES first")

    prompt_file = HERE / args.prompt
    prompt = prompt_file.read_text()
    tag = "" if prompt_file.stem == "prompt-v1" else "-" + prompt_file.stem  # v1 dirs predate this
    system, user_tpl = prompt.split("\n## User\n")
    schema = SCHEMA_VIA if '"mutates_via"' in prompt else SCHEMA
    root = load_project("freecad").root
    s = resolve()
    drv = GraphDatabase.driver(s.uri, auth=s.credentials())
    with drv.session(database=s.database, default_access_mode="READ") as ses:
        rev = loaded_revision(ses)
        check_checkout(root, rev)
        targets = only(args.only, [dict(r) for r in ses.run(TARGETS, primitives=PRIMITIVES)])
        packs = {}
        for t in targets:
            callees = [dict(r) for r in ses.run(CALLEES, uid=t["uid"], primitives=PRIMITIVES)]
            packs[t["uid"]] = pack(t, callees, excerpt(root, t["file"], t["line"], t["end"]))
    drv.close()

    client = anthropic.Anthropic()
    try:  # free check that the credential works, before any paid request
        for m in models:
            client.models.retrieve(m)
    except (anthropic.CredentialsError, anthropic.AuthenticationError, TypeError) as e:
        # TypeError: the SDK found no credential source at all
        sys.exit(f"no working Claude credential ({e}): `ant auth login` or ANTHROPIC_API_KEY")
    spent = 0.0
    lock = threading.Lock()
    for model in models:
        runs = Path.home() / ".cache/codegraph/llm-runs"
        out = runs / f"{date.today()}-dag-mutation-{model}{tag}"
        out.mkdir(parents=True, exist_ok=True)
        records = out / "records.jsonl"
        old = []
        if records.exists():
            old = [json.loads(line) for line in records.read_text().splitlines() if line]
        if {r["provenance"]["prompt_sha"] for r in old} - {sha(prompt)}:
            sys.exit(f"{records} holds records of another prompt version")
        done = finished(old)  # refusals and cut-off answers are asked again
        todo = [t for t in targets if t["uid"] not in done]
        if args.limit:
            todo = todo[: args.limit]
        print(f"{model}: {len(targets)} targets, {len(done)} done, {len(todo)} to run -> {records}")

        def one(t, model=model, records=records):
            nonlocal spent
            with lock:
                if spent >= args.budget_usd:
                    return None
            p = packs[t["uid"]]
            msg, wall = ask(
                client,
                model,
                args.effort,
                args.max_tokens,
                system,
                user_tpl.replace("{pack}", p),
                schema,
            )
            text = next((b.text for b in msg.content if b.type == "text"), "")
            answer = None
            problems = []
            if msg.stop_reason == "refusal":
                problems.append("refusal")
            elif msg.stop_reason == "max_tokens":
                problems.append("length")
            else:
                try:
                    answer = json.loads(text)
                except ValueError:
                    problems.append("no_json")
            problems += [x for x in check(answer, t) if x != "no_json" or not problems]
            usd = cost(msg.model, msg.usage)
            rec = {
                "uid": t["uid"],
                "qname": t["qname"],
                "file": t["file"],
                "line": t["line"],
                "end": t["end"],
                "answer": answer,
                "problems": problems,
                "review": None,
                "provenance": {
                    "job": "dag-mutation",
                    "tier": 3,
                    "route": "reference-run",
                    "prompt": prompt_file.name,
                    "prompt_sha": sha(prompt),
                    "pack_sha": sha(p),
                    "project": "freecad",
                    "revision": rev,
                    "model": model,
                    "served_by": msg.model,
                    "effort": args.effort,
                    "finish": msg.stop_reason,
                    "max_tokens": args.max_tokens,
                    "request_id": msg._request_id,
                },
                "metrics": {
                    "prompt_tokens": msg.usage.input_tokens,
                    "cache_read_tokens": msg.usage.cache_read_input_tokens or 0,
                    "completion_tokens": msg.usage.output_tokens,
                    "wall_s": wall,
                    "cost_usd": round(usd, 5),
                },
                "raw": text,
            }
            with lock:
                spent += usd
                with records.open("a") as f:
                    f.write(json.dumps(rec) + "\n")
            return rec

        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {pool.submit(one, t): t for t in todo}
            for i, fut in enumerate(as_completed(futures), 1):
                t = futures[fut]
                try:
                    rec = fut.result()
                except anthropic.APIStatusError as e:
                    print(f"  [{i}/{len(todo)}] {t['qname']}: API {e.status_code}: {e.message}")
                    continue
                except anthropic.APIConnectionError as e:
                    print(f"  [{i}/{len(todo)}] {t['qname']}: connection error: {e}")
                    continue
                if rec is None:
                    continue
                a = rec["answer"] or {}
                m = rec["metrics"]
                print(
                    f"  [{i}/{len(todo)}] {t['qname']}: {a.get('directness')} {a.get('mutates')} "
                    f"{rec['problems'] or ''} ({m['prompt_tokens']}+{m['completion_tokens']} tok, "
                    f"{m['wall_s']} s, ${m['cost_usd']:.4f})",
                    flush=True,
                )
        print(f"{model}: spent so far ${spent:.2f} of ${args.budget_usd:.2f}")
        if spent >= args.budget_usd:
            print("budget reached: stopping (resume later with a higher --budget-usd)")
            break
    return 0


if __name__ == "__main__":
    sys.exit(main())
