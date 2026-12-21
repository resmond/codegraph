#!/usr/bin/env bash
# Rehearse a night run's load on the real database: load a run folder the way nightly.sh does,
# rebuild the boundaries, run every query and write the graph report. cg-load deletes a
# project's facts before it writes the new ones, so when the load fails (or runs out of time)
# the fallback run is loaded again and the boundaries are rebuilt from it.
#
#   scripts/load-rehearsal.sh RUN FALLBACK_RUN      run folders, or names under the runs folder
#
# Holds the night run's lock, so the two never overlap. It does not touch nightly's state files:
# the next night run still does everything it would have done. LOAD_LIMIT (default 45m) bounds
# each load. Logs and summary: <work>/load-rehearsal-<time>/ (the stream's work folder)
# Exit: 0 all passed; 1 loaded, but a check failed; 2 nothing was touched; 3 load failed, the
# fallback is loaded; 4 load and fallback both failed (the project is incomplete).
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
CACHE="$(cd "$REPO" && uv run --quiet cg-stream path work)" || exit 2   # the stream's ($CODEGRAPH_STREAM)
LIMIT="${LOAD_LIMIT:-45m}"
[[ $# == 2 ]] || { sed -n 2,14p "$0" >&2; exit 2; }
folder() { if [[ -d $1 ]]; then realpath "$1"; else echo "$CACHE/runs/$1"; fi; }
NEW=$(folder "$1"); OLD=$(folder "$2")
OUT="$CACHE/load-rehearsal-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$OUT"; cd "$REPO" || exit 2
exec 9> "$CACHE/nightly.lock"
flock -n 9 || { echo "a night run holds $CACHE/nightly.lock" >&2; exit 2; }

log() { echo "$(date '+%F %T') $*" | tee -a "$OUT/summary.txt"; }
step() {  # step NAME CMD...: run with its output in NAME.log; returns the command's code
  local name=$1 rc t0=$SECONDS; shift
  log "$name: start"
  "$@" > "$OUT/$name.log" 2>&1 8>&-; rc=$?
  log "$name: rc=$rc ($((SECONDS - t0)) s)"
  return $rc
}
project() {
  python3 -c 'import json,sys; print(json.loads(open(sys.argv[1]+"/runs.jsonl").readline())["project"])' "$1"
}

# 1. nothing is deleted unless both runs are complete, are the same project and build a graph
for r in "$NEW" "$OLD"; do
  [[ -s $r/runs.jsonl && ! -e $r/INCOMPLETE ]] || { log "not a complete run: $r"; exit 2; }
done
P=$(project "$NEW"); [[ -n $P && $P == "$(project "$OLD")" ]] || { log "different projects"; exit 2; }
extra=(); [[ $P == freecad ]] && extra=(--lift-types --scan-types)   # as nightly.sh, which overlays annotations after all loads
log "load rehearsal of $P: $(basename "$NEW"), fallback $(basename "$OLD") ($(git rev-parse --short HEAD))"
step build-new uv run cg-load --run "$NEW" --dry-run || exit 2
step build-fallback uv run cg-load --run "$OLD" --dry-run || exit 2
step lift-dry uv run cg-lift-boundaries --run "$NEW" --dry-run || exit 2

# shellcheck source=scripts/writer-lock.sh
source "$REPO/scripts/writer-lock.sh"
writer_lock "load rehearsal of $P" 0 "$OUT" || { log "not started: $WRITER_SAID"; exit 2; }

# 2. the load; from here the project's facts are being replaced
load() { timeout -k 60 "$LIMIT" uv run cg-load --run "$1" "${extra[@]}"; }
if ! step load load "$NEW"; then
  log "load failed: putting the fallback back"
  if step load-fallback load "$OLD"; then
    step boundaries-fallback uv run cg-lift-boundaries
    step annotations-fallback uv run cg-annotations load
    [[ $P == freecad ]] && step structure-fallback uv run cg-structure --project "$P"
    log "done: LOAD FAILED; the fallback is loaded"; exit 3
  fi
  log "done: LOAD AND FALLBACK FAILED; $P is incomplete in the database"; exit 4
fi

# 3. checks: what was built is what the database holds, and the layers on top work
bad=0
step annotations uv run cg-annotations load || bad=1   # a load deletes their links to its facts
compare_counts() {  # as built against as verified, per label and relationship type
  uv run python - "$OUT/load.log" <<'PY'
import re
import sys
from collections import Counter

from codegraph_store.neo4j_load import REL_SPECS

built, held, part = Counter(), Counter(), None
for line in open(sys.argv[1], encoding="utf-8"):
    if not line.startswith("  "):
        part = {"built": "built", "verify": "held"}.get(line.split(" ")[0])
    elif part and (m := re.match(r"  (.+?) +([\d,]+)$", line)):
        name, n = m[1], int(m[2].replace(",", ""))
        if part == "held":
            held[name] = n
        elif name.startswith("rel "):  # several of the model's relations share a type
            built["rel " + REL_SPECS[name[4:]][0]] += n
        elif name.startswith("Symbol:"):  # externals are Symbols too, counted apart
            built["Symbol"] += n
            built[name.split(":")[1]] += n
        else:
            built[name] += n
bad = [k for k in built if built[k] != held[k]]
for k in bad:
    print(f"DIFFERS: {k}: built {built[k]:,}, in the database {held[k]:,}")
print(f"{len(built) - len(bad)} counts equal, {len(bad)} differ")
sys.exit(bool(bad) or not built)
PY
}
section() { awk -v p="$P:" '/^[^ ]/ {on = ($1 == p)} on' "$1"; }
compare_lift() {
  [[ -n $(section "$OUT/lift-dry.log") ]] \
    && diff <(section "$OUT/lift-dry.log") <(section "$OUT/boundaries.log") && echo "same as the dry run"
}
step counts compare_counts || bad=1
if step boundaries uv run cg-lift-boundaries; then step boundary-counts compare_lift || bad=1; else bad=1; fi
if [[ $P == freecad ]]; then step structure uv run cg-structure --project "$P" || bad=1; fi   # as nightly.sh
step queries uv run cg-check-queries || bad=1
step report uv run scripts/graph-report.py --project "$P" --out "$OUT/report.md" || bad=1
if ((bad)); then log "done: loaded; some checks failed"; else log "done: all passed"; fi
exit $bad
