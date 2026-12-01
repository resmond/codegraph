"""Report-only clang-include-cleaner run over a project's own TUs -> JSONL, one record per TU.

Which TUs: the project profile's own code (``is_project_file``: its source dirs minus vendored
code), without generated files in the build dir and the TUs the profile skips. Never edits
anything. Uses the same include setup as cg-extract-cpp (``Toolchain.base_args``), so headers
resolve as in the real build.
Record: {"file", "remove": [[header, line], ...], "add": [header, ...], "errors", "rc", "secs"}
Usage: uv run python scripts/include-report.py OUT.jsonl [--project freecad] [--root PATH]
           [--jobs 6] [--match SUBSTR] [--limit N]
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from codegraph_extract_cpp.toolchain import Toolchain

REMOVE = re.compile(r"^- (\S+) @Line:(\d+)")
ADD = re.compile(r"^\+ (\S+)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--project", default="freecad", help="project profile (default freecad)")
    ap.add_argument("--root", default=None, help="checkout (default: the profile's)")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--match", default="")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()

    tc = Toolchain.for_project(a.project, a.root)
    project, root, build = tc.project, tc.root, tc.build
    extra = [f"--extra-arg={x}" for x in tc.base_args()]
    generated = str(build) + "/"
    files = sorted({
        e["file"] for e in json.loads((build / "compile_commands.json").read_text())
        if project.is_project_file(e["file"]) and not e["file"].startswith(generated)
        and not project.skip_tu(e["file"]) and a.match in e["file"]
    })
    if a.limit:
        files = files[: a.limit]
    done = set()
    if a.out.exists():  # resume
        done = {json.loads(line)["file"] for line in a.out.open()}
    todo = [f for f in files if f not in done]
    print(f"{len(files)} TUs, {len(done)} already done, {len(todo)} to run", flush=True)

    def run(f: str) -> dict:
        t = time.time()
        p = subprocess.run(
            ["clang-include-cleaner-21", "-p", str(build), "--print=changes", *extra, f],
            capture_output=True, text=True, cwd=root,
        )
        out = p.stdout + p.stderr
        return {
            "file": f,
            "remove": [[m[1], int(m[2])] for m in map(REMOVE.match, out.splitlines()) if m],
            "add": [m[1] for m in map(ADD.match, out.splitlines()) if m],
            "errors": out.count(" error: "),
            "rc": p.returncode,
            "secs": round(time.time() - t, 1),
        }

    t0 = time.time()
    with a.out.open("a") as w, ThreadPoolExecutor(a.jobs) as pool:
        futs = [pool.submit(run, f) for f in todo]
        for i, fut in enumerate(as_completed(futs), 1):
            w.write(json.dumps(fut.result()) + "\n")
            w.flush()
            if i % 50 == 0 or i == len(todo):
                print(f"{i}/{len(todo)} ({(time.time() - t0) / 60:.0f} min)", flush=True)


if __name__ == "__main__":
    main()
