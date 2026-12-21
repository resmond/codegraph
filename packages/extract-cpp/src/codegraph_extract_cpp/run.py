"""Parallel, resumable runner: one JSONL file per translation unit.

    uv run cg-extract-cpp --out ~/.cache/codegraph/runs/<run> --workers 6 [--limit N] [--match S]

Re-running with the same --out skips TUs whose output file already exists, so an interrupted
run resumes where it stopped. Progress goes to <out>/progress.log; failures to failures.jsonl.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import multiprocessing as mp
import os
import subprocess
import sys
import time
import traceback
from datetime import UTC, datetime
from pathlib import Path

from codegraph_schema import SCHEMA_VERSION, dumps, streams
from codegraph_schema.projects import DEFAULT_PROJECT
from codegraph_schema.rules import rules_of

from .toolchain import Toolchain, load_compile_db

_W: dict = {}


def _out_name(tc: Toolchain, file: str) -> str:
    rel = tc.rel(file)
    h = hashlib.sha1(rel.encode()).hexdigest()[:10]
    return f"{rel.replace('/', '__')}.{h}.jsonl"


def _settings_changed(out: Path, flow_paths: list[str], rules: str) -> bool:
    """Were the files in ``out`` written with other flow paths, schema or extractor code? Resuming
    would then mix two kinds of run. A run folder without a record is taken as it is."""
    runs = out / "runs.jsonl"
    if not runs.exists():
        return False
    recs = [json.loads(x) for x in runs.read_text().splitlines() if x.strip()]
    if not recs:
        return False
    last = recs[-1]
    return (
        last.get("flow_paths", []) != flow_paths
        or last.get("schema") != SCHEMA_VERSION
        or last.get("rules") != rules
    )


def _init_worker(project: str, root: str, build: str, flow_paths: tuple[str, ...]) -> None:
    import clang.cindex as ci

    from .extract import TuExtractor

    tc = Toolchain.for_project(project, root, build)
    ci.Config.set_library_file(str(tc.libclang))
    _W["tc"] = tc
    _W["ex"] = TuExtractor(tc, ci.Index.create(), tc.base_args(), flow_paths)


def _work(job: tuple[dict, str]) -> dict:
    entry, out = job
    start = time.time()
    try:
        res = _W["ex"].run(entry, Path(out))
        res["ok"] = True
    except Exception as exc:  # recorded, the run continues
        res = {
            "file": _W["tc"].rel(entry["file"]),
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
            "trace": traceback.format_exc(limit=5),
        }
    res["wall_s"] = round(time.time() - start, 2)
    res["pid"] = os.getpid()
    return res


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    streams.add_argument(ap)
    ap.add_argument(
        "--project", default=DEFAULT_PROJECT, help="profile name, of the stream's (cg-project list)"
    )
    ap.add_argument(
        "--root", "--freecad", dest="root", default=None, help="checkout (default: the profile's)"
    )
    ap.add_argument("--build", default=None, help="default: the profile's, under the checkout")
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--limit", type=int, default=0, help="only the first N TUs (testing)")
    ap.add_argument("--match", default="", help="only TUs whose path contains this text")
    ap.add_argument("--maxtasks", type=int, default=40, help="TUs per worker before restart")
    ap.add_argument(
        "--flow-path",
        action="append",
        default=None,
        help="control flow (schema 0.7) for functions in files under this path; repeatable "
        "(default: the profile's [flow] cpp_paths; '' for none)",
    )
    a = ap.parse_args(argv)

    tc = Toolchain.for_project(a.project, a.root, a.build)
    flow_paths = tuple(
        x for x in (a.flow_path if a.flow_path is not None else tc.project.flow_cpp) if x
    )
    out = Path(a.out).expanduser()
    tus_dir = out / "tus"
    tus_dir.mkdir(parents=True, exist_ok=True)

    all_entries = load_compile_db(tc)
    entries = [e for e in all_entries if a.match in e["file"] and not tc.skip_tu(e["file"])]
    # One TU per source file: a file compiled twice (LinuxCNC builds HAL sources for user space
    # and for real time, -DULAPI / -DRTAPI) would write the same output file twice. Keep the
    # entry with the most arguments (the more specific configuration); ties keep the first.
    by_file: dict[str, dict] = {}
    for e in entries:
        if e["file"] not in by_file or len(e["args"]) > len(by_file[e["file"]]["args"]):
            by_file[e["file"]] = e
    if len(by_file) < len(entries):
        print(f"{len(entries) - len(by_file)} duplicate compile entries dropped (one TU per file)")
    entries = list(by_file.values())
    skipped = len(all_entries) - len([e for e in all_entries if not tc.skip_tu(e["file"])])
    # Largest sources first: better load balance at the end of the run.
    entries.sort(
        key=lambda e: os.path.getsize(e["file"]) if os.path.exists(e["file"]) else 0, reverse=True
    )
    if a.limit:
        entries = entries[: a.limit]
    jobs = [(e, str(tus_dir / _out_name(tc, e["file"]))) for e in entries]
    libv, ccv = tc.check_versions()  # refuses to run on a libclang/compiler mismatch
    rules = rules_of("codegraph_extract_cpp", tc.project, tc.version(), libv)
    if _settings_changed(out, list(flow_paths), rules):
        old = list(tus_dir.glob("*.jsonl"))
        for f in old:  # removed, not skipped, so an interrupted run still resumes correctly
            f.unlink()
        print(
            f"other flow paths, schema or extractor code than the run in {out}: "
            f"{len(old)} TUs done again"
        )
    todo = [j for j in jobs if not Path(j[1]).exists()]

    rev = subprocess.run(
        ["git", "-C", str(tc.root), "describe", "--tags", "--always"],
        capture_output=True,
        text=True,
    ).stdout.strip()
    run_rec = {
        "t": "run",
        "tool": "extract-cpp",
        "schema": SCHEMA_VERSION,
        "rules": rules,
        "project": tc.project.name,
        "rev": rev,
        **({"freecad_rev": rev} if tc.project.name == "freecad" else {}),
        "compiler": tc.version(),
        "libclang": f"{tc.libclang} ({libv})",
        "started": datetime.now(UTC).isoformat(timespec="seconds"),
        "tus_total": len(jobs),
        "tus_todo": len(todo),
        "tus_skipped_not_project": skipped,
        "workers": a.workers,
        **({"flow_paths": list(flow_paths)} if flow_paths else {}),
    }
    with (out / "runs.jsonl").open("a") as fh:
        fh.write(dumps(run_rec) + "\n")

    log = (out / "progress.log").open("a", buffering=1)
    fails = (out / "failures.jsonl").open("a", buffering=1)
    log.write(
        f"# {run_rec['started']} start: {len(todo)} of {len(jobs)} TUs to do, "
        f"{a.workers} workers, {tc.project.name} {rev}\n"
    )
    t0, done, failed = time.time(), 0, 0
    ctx = mp.get_context("spawn")
    with ctx.Pool(
        a.workers,
        initializer=_init_worker,
        initargs=(tc.project.name, str(tc.root), str(tc.build), flow_paths),
        maxtasksperchild=a.maxtasks,
    ) as pool:
        for res in pool.imap_unordered(_work, todo, chunksize=1):
            done += 1
            if not res["ok"]:
                failed += 1
                fails.write(json.dumps(res) + "\n")
            el = time.time() - t0
            eta = el / done * (len(todo) - done)
            log.write(
                f"{datetime.now().strftime('%H:%M:%S')} {done}/{len(todo)} "
                f"{'ok ' if res['ok'] else 'ERR'} {res['wall_s']:6.1f}s "
                f"err={res.get('errors', '-')} rec={res.get('records', '-')} "
                f"eta={eta / 3600:.1f}h {res['file']}\n"
            )
    total = time.time() - t0
    log.write(f"# finished: {done} TUs, {failed} failed, {total / 3600:.2f} h\n")
    print(f"done: {done} TUs, {failed} failed, {total / 60:.1f} min -> {out}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
