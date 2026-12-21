#!/usr/bin/env bash
# Unattended baselines for directed edits (docs/tool-tasks.md §3 D/F), as a user service that
# blocks sleep. Waits for codegraph-clangd-index to finish, then:
#   1. build build/release (pixi build-release) and run all C++ tests (ctest, JUnit XML)
#   2. in parallel: clang-include-cleaner report over src/ (no edits) and the Python tests
#      (FreeCADCmd -t 0, 2 h limit, offscreen, throwaway FREECAD_USER_HOME)
# Results: <work>/baseline-<date>-<FreeCAD rev>/ (the stream's work folder; summary.txt first); a second run on
# the same day and revision resumes the include report there. Nothing in FreeCAD's source is edited. Usage: scripts/unattended-baseline.sh      Stop: systemctl --user stop codegraph-baseline
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
FC="$HOME/src/FreeCAD"
WORK="$(cd "$REPO" && uv run --quiet cg-stream path work)"   # the stream's ($CODEGRAPH_STREAM)
OUT="$WORK/baseline-$(date +%F)-$(git -C "$FC" rev-parse --short=10 HEAD)"
if [[ "${1:-}" != --run ]]; then
  mkdir -p "$OUT"
  systemd-run --user --unit=codegraph-baseline --collect -p Nice=10 -p MemoryHigh=16G \
    systemd-inhibit --what=sleep:idle --who=codegraph --why="FreeCAD baselines" \
    "$REPO/scripts/unattended-baseline.sh" --run
  echo "started codegraph-baseline -> $OUT (summary.txt, steps.log)"; exit 0
fi
set +e
export PATH="$HOME/.pixi/bin:$HOME/.local/bin:$PATH"   # user services lack the login PATH
cd "$FC"
log() { echo "$(date '+%F %T') $*" | tee -a "$OUT/steps.log" >> "$OUT/summary.txt"; }
export QT_QPA_PLATFORM=offscreen FREECAD_USER_HOME="$OUT/fc-user-home"
mkdir -p "$FREECAD_USER_HOME"

log "waiting for codegraph-clangd-index"
while systemctl --user is-active -q codegraph-clangd-index; do sleep 30; done
log "clangd index: $(tail -1 "$HOME/.cache/codegraph/clangd-index.log")"

log "build-release start (FreeCAD $(git rev-parse --short=10 HEAD))"
pixi run build-release > "$OUT/build.log" 2>&1; rc=$?
log "build-release rc=$rc ($(grep -c 'error:' "$OUT/build.log") 'error:' lines); last: $(tail -1 "$OUT/build.log")"
if (( rc == 0 )); then
  log "ctest start"
  pixi run ctest --test-dir build/release -j6 --timeout 600 \
    --output-junit "$OUT/ctest-junit.xml" > "$OUT/ctest.log" 2>&1; rc=$?
  log "ctest rc=$rc: $(grep -E 'tests passed|tests failed' "$OUT/ctest.log" | tail -1)"
  grep -E '^\s+[0-9]+ - .*\((Failed|Timeout|SEGFAULT|Subprocess|Not Run|Exception)' "$OUT/ctest.log" \
    | head -40 >> "$OUT/summary.txt"
else
  log "ctest skipped: build failed (see build.log)"
fi

log "include-cleaner report + Python tests start (parallel)"
( cd "$REPO" && uv run python scripts/include-report.py "$OUT/include-cleaner.jsonl" --jobs 6 \
    > "$OUT/include-cleaner.log" 2>&1; echo "include-cleaner rc=$?" >> "$OUT/include-cleaner.log" ) &
( timeout -k 60 2h pixi run build/release/bin/FreeCADCmd -t 0 > "$OUT/pytests.log" 2>&1
  echo "pytests rc=$?" >> "$OUT/pytests.log" ) &
wait
log "include-cleaner: $(tail -2 "$OUT/include-cleaner.log" | tr '\n' ' ')"
python3 -I - "$OUT/include-cleaner.jsonl" "$FC" >> "$OUT/summary.txt" <<'PY'
import json, sys, collections
rows = [json.loads(l) for l in open(sys.argv[1])]
mod = collections.defaultdict(lambda: [0, 0, 0, 0])
for r in rows:
    parts = r["file"].removeprefix(sys.argv[2].rstrip("/") + "/").split("/")
    pre = ""
    if parts[0] == "tests":  # tests/src/<area>/... -> tests/<area>
        pre, parts = "tests/", parts[1:]
    if parts[0] == "src":
        parts = parts[1:]
    key = pre + ("/".join(parts[:2]) if parts[0] == "Mod" else parts[0])
    m = mod[key]; m[0] += 1; m[1] += len(r["remove"]); m[2] += len(r["add"]); m[3] += r["errors"] > 0
print(f"  {len(rows)} TUs; per module: TUs, unused includes, missing includes, TUs with errors")
for k, (n, rm, add, err) in sorted(mod.items(), key=lambda kv: -kv[1][1]):
    print(f"  {k:28} {n:5} {rm:6} {add:7} {err:4}")
PY
log "pytests: $(grep -E '^Ran [0-9]+ tests|^OK|^FAILED|pytests rc=' "$OUT/pytests.log" | tail -3 | tr '\n' ' ')"
log "done"
