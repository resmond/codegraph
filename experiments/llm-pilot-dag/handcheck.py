"""Hand check of the pilot's records: a random sample beside its source, then precision.

    uv run python experiments/llm-pilot-dag/handcheck.py sample [--run DIR] [-n 30] [--seed 1]
    uv run python experiments/llm-pilot-dag/handcheck.py score  [--run DIR]

``sample`` writes two files into the run directory (never committed):
- ``handcheck.md``: each sampled record's answer and evidence, and the function's source at the
  run's revision (from git, so the checkout may have moved on), evidence lines marked ``>``;
- ``review.toml``: one ``[[review]]`` per sampled record to fill in: ``verdict`` (accepted,
  rejected or corrected), ``corrected`` (the answer fields that should have been different),
  ``note``. An existing ``review.toml`` is never overwritten.

``score`` reads the filled ``review.toml``, writes ``review.jsonl`` (one review record per
verdict, keyed by the target's uid and anchored to its file, line and source hash, with the
job, prompt and pack hashes and revision it reviews) and prints the precision.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import subprocess
import sys
import tomllib
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from codegraph_schema.projects import load_project

sys.path.insert(0, str(Path(__file__).parent))
from run import check  # noqa: E402  (the runner's own output check)

RUNS = Path.home() / ".cache/codegraph/llm-runs"
VERDICTS = ("accepted", "rejected", "corrected")
FIELDS = ("mutates", "directness", "conditional", "summary", "evidence", "confidence")
CONTEXT = 2  # source lines shown around the function


def latest_run() -> Path:
    runs = sorted(p for p in RUNS.glob("*-dag-mutation") if (p / "records.jsonl").exists())
    if not runs:
        sys.exit(f"no run with records.jsonl under {RUNS}")
    return runs[-1]


def read_records(run: Path) -> list[dict]:
    lines = (run / "records.jsonl").read_text().splitlines()
    last = {}  # a resumed run may append a target again; its last record counts
    for line in lines:
        if line.strip():
            r = json.loads(line)
            last[r["uid"]] = r
    return list(last.values())


def source_at(root: Path, revision: str, file: str) -> list[str]:
    sha = revision.rsplit("-g", 1)[-1]
    out = subprocess.run(
        ["git", "-C", str(root), "show", f"{sha}:{file}"], capture_output=True, text=True
    )
    if out.returncode:
        sys.exit(f"git show {sha}:{file} failed: {out.stderr.strip()}")
    return out.stdout.splitlines()


def snippet_sha(lines: list[str], start: int, end: int) -> str:
    return hashlib.sha256("\n".join(lines[start - 1 : end]).encode()).hexdigest()[:16]


def evidence_lines(answer: dict) -> set[int]:
    got = set()
    for ev in answer.get("evidence") or []:
        parts = str(ev).rsplit(":", 2)
        for p in parts[1:]:
            if p.isdigit():
                got.add(int(p))
                break
    return got


def section(i: int, r: dict, lines: list[str]) -> str:
    a = r["answer"] or {}
    marked = evidence_lines(a)
    problems = check(r["answer"], r)  # again, with the runner's current rules
    first, last = max(1, r["line"] - CONTEXT), min(len(lines), r["end"] + CONTEXT)
    src = [f"{'>' if n in marked else ' '}{n:5d}  {lines[n - 1]}" for n in range(first, last + 1)]
    out = [
        f"## {i}. `{r['qname']}`",
        "",
        f"`{r['file']}:{r['line']}-{r['end']}` · uid `{r['uid']}`",
        "",
        f"- **mutates:** {', '.join(a.get('mutates') or []) or '(nothing)'}",
        f"- **directness:** {a.get('directness')} · **conditional:** {a.get('conditional')}"
        f" · **confidence:** {a.get('confidence')}",
        f"- **summary:** {a.get('summary')}",
        f"- **evidence:** {', '.join(a.get('evidence') or []) or '(none)'}",
    ]
    if problems:
        out.append(f"- **problems:** {', '.join(problems)}")
    out += ["", "```cpp", *src, "```", ""]
    return "\n".join(out)


def toml_str(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)  # a JSON string is a valid TOML basic string


def sample(args: argparse.Namespace) -> int:
    run = args.run or latest_run()
    review = run / "review.toml"
    if review.exists() and not args.force:
        sys.exit(f"{review} exists (it may hold verdicts); --force writes over it")
    records = read_records(run)
    answered = [r for r in records if r["answer"] is not None]
    failed = Counter(p for r in records if r["answer"] is None for p in r["problems"])
    picked = sorted(
        random.Random(args.seed).sample(answered, min(args.n, len(answered))),
        key=lambda r: (r["file"], r["line"]),
    )
    root = load_project("freecad").root
    cache: dict[tuple[str, str], list[str]] = {}
    sections, entries = [], []
    for i, r in enumerate(picked, 1):
        key = (r["provenance"]["revision"], r["file"])
        if key not in cache:
            cache[key] = source_at(root, *key)
        sections.append(section(i, r, cache[key]))
        entries.append(
            "\n".join(
                [
                    "[[review]]",
                    f"n = {i}",
                    f"uid = {toml_str(r['uid'])}",
                    f"qname = {toml_str(r['qname'])}",
                    'verdict = ""  # accepted | rejected | corrected',
                    'corrected = {}  # e.g. { directness = "indirect", mutates = ["links"] }',
                    'note = ""',
                ]
            )
        )
    head = [
        f"# Hand check: {run.name}",
        "",
        f"{len(picked)} of {len(answered)} answered records (seed {args.seed}); "
        f"{len(records) - len(answered)} more have no answer"
        + (f" ({', '.join(f'{k} {v}' for k, v in failed.items())})" if failed else "")
        + ".",
        "",
        "For each: is the answer right about this function's own body? Fill in `review.toml`: "
        "`accepted` (right as it stands), `corrected` (partly right: put the right values in "
        "`corrected`), `rejected` (wrong, or no usable answer). Lines marked `>` are the "
        "model's evidence.",
        "",
    ]
    (run / "handcheck.md").write_text("\n".join(head + sections))
    review.write_text(
        f"# Hand check of {run.name}: see handcheck.md beside this file.\n"
        'reviewer = ""\n\n' + "\n\n".join(entries) + "\n"
    )
    print(f"{len(picked)} records -> {run / 'handcheck.md'}\nverdicts -> {review}")
    return 0


def score(args: argparse.Namespace) -> int:
    run = args.run or latest_run()
    data = tomllib.loads((run / "review.toml").read_text())
    by_uid = {r["uid"]: r for r in read_records(run)}
    root = load_project("freecad").root
    now = datetime.now(UTC).isoformat(timespec="seconds")
    out, verdicts, fields, bad = [], Counter(), Counter(), []
    for e in data.get("review", []):
        v = e.get("verdict", "")
        if not v:
            continue
        r = by_uid.get(e["uid"])
        if v not in VERDICTS or r is None:
            bad.append(f"{e.get('n')}: {'unknown uid' if r is None else f'verdict {v!r}'}")
            continue
        corrected = e.get("corrected") or {}
        if unknown := set(corrected) - set(FIELDS):
            bad.append(f"{e.get('n')}: corrected has {', '.join(sorted(unknown))}")
            continue
        if bool(corrected) != (v == "corrected"):
            bad.append(f"{e.get('n')}: fill corrected for, and only for, verdict corrected")
            continue
        verdicts[v] += 1
        fields.update(corrected.keys())
        lines = source_at(root, r["provenance"]["revision"], r["file"])
        p = r["provenance"]
        out.append(
            {
                "uid": r["uid"],
                "symbol": r["qname"],
                "anchor": {
                    "file": r["file"],
                    "line": r["line"],
                    "end": r["end"],
                    "snippet_sha": snippet_sha(lines, r["line"], r["end"]),
                },
                "job": p["job"],
                "prompt": p["prompt"],
                "prompt_sha": p["prompt_sha"],
                "pack_sha": p["pack_sha"],
                "revision": p["revision"],
                "verdict": v,
                "corrected": corrected,
                "reviewer": data.get("reviewer", ""),
                "note": e.get("note", ""),
                "at": now,
            }
        )
    for line in bad:
        print(f"skipped {line}", file=sys.stderr)
    n = sum(verdicts.values())
    if not n:
        print("no verdicts yet")
        return 1
    with (run / "review.jsonl").open("w") as f:
        f.writelines(json.dumps(o, ensure_ascii=False) + "\n" for o in out)
    acc, cor = verdicts["accepted"], verdicts["corrected"]
    print(f"{n} reviewed: " + ", ".join(f"{k} {verdicts[k]}" for k in VERDICTS))
    print(f"precision, strict (accepted): {acc / n:.0%}")
    print(f"precision, lenient (accepted or corrected): {(acc + cor) / n:.0%}")
    if fields:
        print("fields corrected: " + ", ".join(f"{k} {c}" for k, c in fields.most_common()))
    print(f"-> {run / 'review.jsonl'}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sample", help="write handcheck.md and review.toml")
    s.add_argument("--run", type=Path, help="run directory (default: the latest)")
    s.add_argument("-n", type=int, default=30, help="records to sample")
    s.add_argument("--seed", type=int, default=1)
    s.add_argument("--force", action="store_true", help="write over an existing review.toml")
    c = sub.add_parser("score", help="read review.toml, write review.jsonl, print precision")
    c.add_argument("--run", type=Path, help="run directory (default: the latest)")
    args = ap.parse_args()
    return sample(args) if args.cmd == "sample" else score(args)


if __name__ == "__main__":
    sys.exit(main())
