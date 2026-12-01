#!/usr/bin/env python3
"""Build clangd's background index for the whole FreeCAD tree, then exit.

clangd has no "index and quit" mode: its background indexer starts when a client opens a file,
and it reports progress over LSP ($/progress, token "backgroundIndexProgress"). This is that
client: it starts scripts/fc-clangd.sh, opens one file, logs progress and shuts clangd down when
the queue is empty. The index goes to <build>/.cache/clangd/index, the same one Serena and editors
use, and files that are already indexed and unchanged are skipped, so a rerun resumes.

Usage: scripts/clangd-index.py [--jobs N] [--log FILE]   (normally via scripts/clangd-index.sh)
Stdlib only.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

from codegraph_schema.projects import load_project

FREECAD = load_project("freecad").root  # $CODEGRAPH_FREECAD_ROOT / config file / profile
WRAPPER = Path(__file__).resolve().parent / "fc-clangd.sh"
OPEN_FILE = FREECAD / "src" / "App" / "Document.cpp"


def send(proc: subprocess.Popen, msg: dict) -> None:
    body = json.dumps(msg).encode()
    proc.stdin.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
    proc.stdin.flush()


def recv(proc: subprocess.Popen) -> dict | None:
    length = None
    while True:
        line = proc.stdout.readline()
        if not line:
            return None  # clangd exited
        line = line.strip()
        if not line:
            break
        if line.lower().startswith(b"content-length:"):
            length = int(line.split(b":")[1])
    return json.loads(proc.stdout.read(length))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--log", type=Path, default=None)
    a = ap.parse_args()
    out = open(a.log, "a", buffering=1) if a.log else sys.stdout

    def log(text: str) -> None:
        print(f"{time.strftime('%F %T')} {text}", file=out, flush=True)

    proc = subprocess.Popen(
        [str(WRAPPER), "--background-index", f"-j={a.jobs}", "--log=error"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        cwd=FREECAD,
    )
    send(proc, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "processId": None,
        "rootUri": FREECAD.as_uri(),
        "capabilities": {"window": {"workDoneProgress": True}},
    }})
    send(proc, {"jsonrpc": "2.0", "method": "initialized", "params": {}})
    send(proc, {"jsonrpc": "2.0", "method": "textDocument/didOpen", "params": {"textDocument": {
        "uri": OPEN_FILE.as_uri(), "languageId": "cpp", "version": 1,
        "text": OPEN_FILE.read_text(errors="replace"),
    }}})
    log(f"clangd started (-j={a.jobs}), opened {OPEN_FILE.relative_to(FREECAD)}")

    t0, last, began = time.time(), "", False
    while True:
        msg = recv(proc)
        if msg is None:
            log("clangd exited unexpectedly")
            return 1
        if msg.get("method") == "window/workDoneProgress/create":
            send(proc, {"jsonrpc": "2.0", "id": msg["id"], "result": None})
            continue
        if msg.get("method") != "$/progress":
            continue
        p = msg["params"]
        if p.get("token") != "backgroundIndexProgress":
            continue
        v = p["value"]
        if v["kind"] == "begin":
            began = True
            log(f"indexing: {v.get('title', '')}")
        elif v["kind"] == "report":
            text = f"{v.get('message', '')} ({v.get('percentage', '?')}%)"
            # log at most one line per percent
            if text.split("(")[-1] != last.split("(")[-1]:
                log(text)
            last = text
        elif v["kind"] == "end" and began:
            log(f"index complete after {(time.time() - t0) / 60:.0f} min; last: {last}")
            break

    send(proc, {"jsonrpc": "2.0", "id": 2, "method": "shutdown", "params": None})
    send(proc, {"jsonrpc": "2.0", "method": "exit", "params": None})
    try:
        proc.wait(timeout=60)
    except subprocess.TimeoutExpired:
        proc.kill()
    return 0


if __name__ == "__main__":
    sys.exit(main())
