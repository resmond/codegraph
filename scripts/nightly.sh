#!/usr/bin/env bash
# codegraph nightly: long-running parse / analysis / upload work, run unattended at night.
#
#   scripts/nightly.sh install          install + enable the user timer (23:30 daily)
#   scripts/nightly.sh start            start a night run now (background user service)
#   scripts/nightly.sh queue "<cmd>"    add a task for tonight (runs in this repo, bash -c)
#   scripts/nightly.sh queue            list tonight's queue
#   scripts/nightly.sh status           timer, current run, last summary
#   scripts/nightly.sh run              the run itself (what the service executes)
#   scripts/nightly.sh run --dry-run    walk the steps and decisions; run and change nothing
#
# A run, in order (a failed step skips only what depends on it):
#   1. sync      fast-forward ~/src/FreeCAD to upstream main - only if clean and on main
#   2. build     pixi run build-release (compile_commands + generated sources for the parse)
#   3. extract   cg-extract-cpp / -py / -git into runs/<date>-freecad-<rev> (skipped when the
#                revision was already loaded by an earlier night; FORCE_REINDEX=1 overrides)
#   4. load      cg-load --lift-types --scan-types --annotations
#   5. docs      cadcam-kg: make load + make snapshot; live.md kept in the night's folder
#   6. queue     tasks added with `queue` during the day; the queue is emptied, results logged
#   7. baseline  scripts/unattended-baseline.sh --run (C++ + Python tests, include report)
# Results: ~/.cache/codegraph/nightly-<date>/summary.txt (also nightly-latest/). FreeCAD's
# source is never edited; a pull only happens when nothing local could be lost.
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
FC="${FREECAD_SRC:-$HOME/src/FreeCAD}"
KG="${CADCAM_KG:-$HOME/projects/cadcam-kg}"
CACHE="$HOME/.cache/codegraph"
QUEUE="${NIGHTLY_QUEUE:-$HOME/.config/codegraph/nightly.queue}"
STATE="$CACHE/nightly.state"        # last revision loaded by a night run
UNITS="$HOME/.config/systemd/user"
export PATH="$HOME/.pixi/bin:$HOME/.local/bin:$PATH"   # user services lack the login PATH

case "${1:-}" in
install)
  mkdir -p "$UNITS"
  install -m 644 "$REPO/systemd/codegraph-nightly.service" "$REPO/systemd/codegraph-nightly.timer" "$UNITS/"
  systemctl --user daemon-reload
  systemctl --user enable --now codegraph-nightly.timer
  systemctl --user list-timers codegraph-nightly.timer --no-pager
  [[ "$(loginctl show-user "$USER" -p Linger --value 2>/dev/null)" == yes ]] \
    || echo "note: linger is off - the timer fires only while you are logged in." \
            "To run while logged out:  sudo loginctl enable-linger $USER"
  exit 0 ;;
start)
  systemctl --user start --no-block codegraph-nightly.service
  echo "started codegraph-nightly; follow: journalctl --user -fu codegraph-nightly"; exit 0 ;;
queue)
  mkdir -p "$(dirname "$QUEUE")"; touch "$QUEUE"
  if [[ -n "${2:-}" ]]; then printf '%s\n' "$2" >> "$QUEUE"; echo "queued for tonight: $2"; fi
  echo "queue ($QUEUE):"; grep -v '^\s*\(#\|$\)' "$QUEUE" | nl -ba || true; exit 0 ;;
status)
  systemctl --user list-timers codegraph-nightly.timer --no-pager
  systemctl --user is-active -q codegraph-nightly && echo "a night run is in progress"
  [[ -f "$CACHE/nightly-latest/summary.txt" ]] && { echo; cat "$CACHE/nightly-latest/summary.txt"; }
  exit 0 ;;
run) DRY=0; [[ "${2:-}" == --dry-run ]] && DRY=1 ;;
*) sed -n '2,24p' "$0"; exit 2 ;;
esac

# ---------------------------------------------------------------------------------- the run
OUT="$CACHE/nightly-$(date +%F)$( ((DRY)) && echo -dry)"
mkdir -p "$OUT"
exec 9> "$CACHE/nightly.lock"
flock -n 9 || { echo "another night run holds $CACHE/nightly.lock" >&2; exit 1; }
((DRY)) || ln -sfn "$OUT" "$CACHE/nightly-latest"
SUMMARY="$OUT/summary.txt"
log() { echo "$(date '+%F %T') $*" | tee -a "$OUT/steps.log" >> "$SUMMARY"; }
declare -A RC
step() {  # step NAME CMD...: run, log rc and duration, keep the output in NAME.log
  local name=$1; shift
  local t0=$SECONDS
  log "$name: start"
  if ((DRY)) && [[ $name != sync ]]; then
    echo "dry run: would run $*" > "$OUT/$name.log"; RC[$name]=0
  else
    ( "$@" ) > "$OUT/$name.log" 2>&1   # subshell: a step's cd or exit cannot leak
    RC[$name]=$?
  fi
  log "$name: rc=${RC[$name]} ($(( (SECONDS - t0) / 60 )) min); last: $(tail -1 "$OUT/$name.log" | cut -c1-160)"
  return "${RC[$name]}"
}
skip() { RC[$1]=skip; log "$1: skipped - $2"; }

log "night run start (codegraph $(git -C "$REPO" rev-parse --short HEAD), FreeCAD $(git -C "$FC" describe --always))"
while systemctl --user is-active -q codegraph-clangd-index; do sleep 60; done

# 1. sync: fast-forward only when nothing local can be lost
sync_freecad() {
  local branch; branch=$(git -C "$FC" rev-parse --abbrev-ref HEAD)
  [[ "$branch" == main ]] || { echo "not on main ($branch)"; return 3; }
  [[ -z "$(git -C "$FC" status --porcelain --untracked-files=no)" ]] || { echo "local changes"; return 3; }
  if ((DRY)); then echo "dry run: clean on main - would fast-forward to origin/main"; return 0; fi
  git -C "$FC" fetch --quiet origin main && git -C "$FC" merge --ff-only --quiet origin/main \
    && echo "now at $(git -C "$FC" describe --always)"
}
if ! step sync sync_freecad && [[ ${RC[sync]} == 3 ]]; then
  log "sync: FreeCAD left as is ($(tail -1 "$OUT/sync.log"))"
fi
REV=$(git -C "$FC" rev-parse --short=10 HEAD)

# 2. build
build() { cd "$FC" && pixi run build-release; }
step build build

# 3 + 4. extract and load
RUN="$CACHE/runs/$(date +%F)-freecad-$REV"
if [[ ${RC[build]} != 0 ]]; then
  skip extract "build failed"; skip load "build failed"
elif [[ "${FORCE_REINDEX:-0}" != 1 && -f "$STATE" && "$(cat "$STATE")" == "$REV" ]]; then
  skip extract "FreeCAD $REV is already loaded (FORCE_REINDEX=1 to redo)"; skip load "nothing new"
else
  extract() {
    cd "$REPO" \
      && uv run cg-extract-cpp --out "$RUN" --workers "${NIGHTLY_WORKERS:-6}" \
      && uv run cg-extract-py --out "$RUN" \
      && uv run cg-extract-git --out "$RUN"
  }
  if step extract extract; then
    load() { cd "$REPO" && uv run cg-load --run "$RUN" --lift-types --scan-types --annotations; }
    step load load && ! ((DRY)) && echo "$REV" > "$STATE"
  else
    skip load "extraction failed"
  fi
fi

# 5. documentation refresh (cadcam-kg)
docs() {
  [[ -d "$KG" ]] || { echo "no cadcam-kg at $KG"; return 3; }
  cd "$KG" && make all && make load && make snapshot && cp build/snapshot/live.md "$OUT/live.md"
}
step docs docs

# 6. queued tasks: run each once, empty the queue, keep the results
run_queue() {
  [[ -s "$QUEUE" ]] || { echo "queue empty"; return 0; }
  local taken="$OUT/queue.taken" failed=0 n=0
  mv "$QUEUE" "$taken" && touch "$QUEUE"
  while IFS= read -r cmd; do
    [[ "$cmd" =~ ^[[:space:]]*(#|$) ]] && continue
    n=$((n + 1)); echo "[$n] $cmd"
    ( cd "$REPO" && bash -c "$cmd" ) > "$OUT/queue-$n.log" 2>&1
    local rc=$?; echo "[$n] rc=$rc (log queue-$n.log)"
    (( rc == 0 )) || { failed=$((failed + 1)); printf '%s\n' "$cmd" >> "$OUT/queue.failed"; }
  done < "$taken"
  echo "$n task(s), $failed failed${failed:+ (re-queue from $OUT/queue.failed)}"
  (( failed == 0 ))
}
step queue run_queue

# 7. baseline tests (reuses the existing script; it writes ~/.cache/codegraph/baseline-<date>)
if [[ ${RC[build]} == 0 ]]; then
  step baseline "$REPO/scripts/unattended-baseline.sh" --run
else
  skip baseline "build failed"
fi

failed=$(for k in "${!RC[@]}"; do [[ ${RC[$k]} != 0 && ${RC[$k]} != skip && ${RC[$k]} != 3 ]] && echo "$k"; done | sort | tr '\n' ' ')
log "night run done; ${failed:+failed: $failed}${failed:-all steps ok or skipped}"
[[ -z "$failed" ]]
