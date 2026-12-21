#!/usr/bin/env bash
# codegraph nightly: long-running parse / analysis / upload work, run unattended at night.
#
# Every command works for one stream: CODEGRAPH_STREAM=<stream> scripts/nightly.sh ... (its
# configuration: ~/.config/codegraph/streams/<stream>.toml, codegraph_schema/streams.py).
#
#   scripts/nightly.sh install          install + enable the stream's timer (23:30 daily)
#   scripts/nightly.sh start            start a night run now (background user service)
#   scripts/nightly.sh queue "<cmd>"    add a task for tonight (runs in this repo, bash -c)
#   scripts/nightly.sh queue            list tonight's queue
#   scripts/nightly.sh status           timer, current run, last summary
#   scripts/nightly.sh run              the run itself (what the service executes)
#   scripts/nightly.sh run --dry-run    walk the steps and decisions; run and change nothing
#
# A run, in order (a failed step skips only what depends on it). Steps 1-4 run per project
# ($NIGHTLY_PROJECTS, default the stream's [night] projects, else all its profiles; read with
# `uv run cg-project`):
#   1. sync-<p>     follow: fast-forward the profile's branch - only if clean and on it;
#                   pin: check out the profile's tag/commit - only if clean
#   2. build-<p>    the profile's build command (FreeCAD: pixi build-release; OpenSCAD:
#                   incremental ninja; NodeGraphQt: none)
#   3. extract-<p>  cg-extract-cpp / -py / -git --project <p> into runs/<date>-<p>-<rev>
#                   (skipped when this revision was loaded under this schema version by an
#                   earlier night; FORCE_REINDEX=1 overrides)
#   4. load-<p>     cg-load (replaces that project's facts only); FreeCAD's adds
#                   --lift-types --scan-types
#   4b. boundaries  cg-lift-boundaries after the loads (when any project was loaded)
#   4b'. annotations cg-annotations load after the loads (when any project was loaded): a load
#                   deletes the links from annotations to its project's facts
#   4c. structure   cg-structure after FreeCAD's load (users and clusters of its files)
#   4c'. lineage    cg-scan-sources load after the loads: where each kind of fact comes from
#                   (tools, their elements and options, builds), linked to each :Run
#   4d. history-<p> cg-history: what came and went since the last run; `since` on live facts
#   4e. answers  cg-check-answers: questions with known answers (questions/), asked of the new
#                load; fails when the graph answers worse than it did
#   4f. findings-<p>, findings-graph, findings-areas  cg-findings: ruff and clang-tidy over
#                $NIGHTLY_FINDINGS (default "freecad nodegraphqt graphkit-core qt-graphkit
#                qt-graphkit-app linuxcnc openscad"), every night; results in a ledger per project
#                (the stream's findings folder), then :Finding nodes in the graph, then where
#                they sit (findings/areas.txt in the night's folder)
#   5. hook-<n>  post-run hooks: each executable *.sh in $NIGHTLY_HOOKS (default the stream's
#                [night] hooks), in name order, with $NIGHTLY_OUT = the night's
#                folder; exit 3 = skipped. Machine-specific follow-ups live there, not here.
#   6. queue     tasks added with `queue` during the day; the queue is emptied, results logged
#   7. baseline  scripts/unattended-baseline.sh --run (C++ + Python tests, include report)
# Results: <work>/nightly-<date>/summary.txt (also nightly-latest/; <work> is the stream's work
# folder, `cg-stream path work`). FreeCAD's
# source is never edited; a pull only happens when nothing local could be lost.
# Partial runs (scripts/pipeline.sh): NIGHTLY_STEPS = the steps to run (default "sync build
# extract load findings hooks queue baseline"; the others are logged as skipped; load without
# extract loads the newest runs/*-<p>-<rev> of the checked-out revision); NIGHTLY_OUT = the results
# folder (default <work>/nightly-<date>; nightly-latest points to it - only then:
# a run with its own NIGHTLY_OUT, e.g. a pipeline.sh run, leaves nightly-latest alone);
# NIGHTLY_WORK = where run folders and the loaded / extracted records are kept (default <work>,
# with run folders in the stream's runs folder). With its own NIGHTLY_WORK (pipeline.sh try) an extraction never continues
# an earlier one, and `load` without an extraction there falls back to the usual run folders.
# One writer at a time: the run takes the database's lock before its first load and keeps it
# through the hooks (scripts/writer-lock.sh), waiting NIGHTLY_LOCK_WAIT minutes (default 60) for
# another machine. NIGHTLY_HISTORY=no: this machine does not keep the history ledgers.
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
UNITS="$HOME/.config/systemd/user"
export PATH="$HOME/.pixi/bin:$HOME/.local/bin:$PATH"   # user services lack the login PATH
# One stream per run (codegraph_schema.streams): its projects, state folders, hooks, queue and graph
# come from ~/.config/codegraph/streams/$CODEGRAPH_STREAM.toml. No stream, no run.
[[ -n ${CODEGRAPH_STREAM:-} ]] \
  || { echo "nightly.sh: name the stream: CODEGRAPH_STREAM=<stream> $0 ${1:-}" >&2; exit 2; }
export CODEGRAPH_STREAM
stream() { (cd "$REPO" && uv run --quiet cg-stream "$@"); }
CACHE="$(stream path work)" || exit 2   # night state, results, the lock, nightly-latest
RUNS="$(stream path runs)" || exit 2
PROJECTS="${NIGHTLY_PROJECTS:-$(stream projects)}" || exit 2
HOOKS="${NIGHTLY_HOOKS:-$(stream path hooks)}" || exit 2
QUEUE="${NIGHTLY_QUEUE:-$(stream path queue)}" || exit 2
STEPS=" ${NIGHTLY_STEPS:-sync build extract load findings hooks queue baseline} "
want() { [[ $STEPS == *" $1 "* ]]; }
WORK="${NIGHTLY_WORK:-$CACHE}"
RUNDIR="$RUNS"                     # where this run extracts to
if [[ $WORK != "$CACHE" ]]; then   # nothing outside $WORK may take a try for a real run
  RUNDIR="$WORK/runs"
  export CODEGRAPH_RUNS="$WORK/runs:$RUNS" CODEGRAPH_HISTORY="$WORK/history"
fi
STATE="$WORK/nightly.state"        # FreeCAD: "<rev> <schema> [flow:...]" loaded by a night run
state_file() { [[ $1 == freecad ]] && echo "$STATE" || echo "$WORK/nightly-$1.state"; }
UNIT="codegraph-nightly@$CODEGRAPH_STREAM"   # one timer per stream (systemd/*@.*)

case "${1:-}" in
install)
  mkdir -p "$UNITS"
  sed "s|@REPO@|$REPO|g" "$REPO/systemd/codegraph-nightly@.service" > "$UNITS/codegraph-nightly@.service"
  install -m 644 "$REPO/systemd/codegraph-nightly@.timer" "$UNITS/"
  systemctl --user daemon-reload
  systemctl --user enable --now "$UNIT.timer"
  systemctl --user list-timers "$UNIT.timer" --no-pager
  [[ "$(loginctl show-user "$USER" -p Linger --value 2>/dev/null)" == yes ]] \
    || echo "note: linger is off - the timer fires only while you are logged in." \
            "To run while logged out:  sudo loginctl enable-linger $USER"
  exit 0 ;;
start)
  systemctl --user start --no-block "$UNIT.service"
  echo "started $UNIT; follow: journalctl --user -fu $UNIT"; exit 0 ;;
queue)
  mkdir -p "$(dirname "$QUEUE")"; touch "$QUEUE"
  if [[ -n "${2:-}" ]]; then printf '%s\n' "$2" >> "$QUEUE"; echo "queued for tonight: $2"; fi
  echo "queue ($QUEUE):"; grep -v '^\s*\(#\|$\)' "$QUEUE" | nl -ba || true; exit 0 ;;
status)
  systemctl --user list-timers "$UNIT.timer" --no-pager
  systemctl --user is-active -q "$UNIT" && echo "a night run is in progress"
  [[ -f "$CACHE/nightly-latest/summary.txt" ]] && { echo; cat "$CACHE/nightly-latest/summary.txt"; }
  exit 0 ;;
run) DRY=0; [[ "${2:-}" == --dry-run ]] && DRY=1 ;;
*) awk 'NR > 1 && !/^#/ {exit} NR > 1' "$0"; exit 2 ;;
esac

# ---------------------------------------------------------------------------------- the run
OUT="${NIGHTLY_OUT:-$CACHE/nightly-$(date +%F)}$( ((DRY)) && echo -dry)"
mkdir -p "$OUT" "$CACHE" "$WORK"   # $CACHE too: holds the lock, and need not exist on a new machine
exec 9> "$CACHE/nightly.lock"
flock -n 9 || { echo "another night run holds $CACHE/nightly.lock" >&2; exit 1; }
((DRY)) || [[ -n ${NIGHTLY_OUT:-} ]] || ln -sfn "$OUT" "$CACHE/nightly-latest"   # the night run's own folder only
SUMMARY="$OUT/summary.txt"
log() { echo "$(date '+%F %T') $*" | tee -a "$OUT/steps.log" >> "$SUMMARY"; }
declare -A RC LOADED
# shellcheck source=scripts/writer-lock.sh
source "$REPO/scripts/writer-lock.sh"
step() {  # step NAME CMD...: run, log rc and duration, keep the output in NAME.log
  local name=$1; shift
  local t0=$SECONDS
  log "$name: start"
  if ((DRY)) && [[ $name != sync-* ]]; then
    echo "dry run: would run $*" > "$OUT/$name.log"; RC[$name]=0
  else
    ( "$@" ) > "$OUT/$name.log" 2>&1 8>&-   # subshell: a step's cd or exit cannot leak
    RC[$name]=$?
  fi
  log "$name: rc=${RC[$name]} ($(( (SECONDS - t0) / 60 )) min); last: $(tail -1 "$OUT/$name.log" | cut -c1-160)"
  return "${RC[$name]}"
}
lock() {  # lock STEP: true when this run may write; else the step is recorded as failed
  ((DRY)) && return 0
  [[ -z ${CODEGRAPH_WRITER:-} ]] || return 0
  if [[ -z ${NOLOCK:-} ]]; then
    log "writer lock: asked for (waits up to ${NIGHTLY_LOCK_WAIT:-60} min)"
    if writer_lock "$(basename "$OUT")" "${NIGHTLY_LOCK_WAIT:-60}" "$OUT"; then log "writer lock: held"; return 0; fi
  fi
  NOLOCK=1; RC[$1]=1   # asked once: the other steps do not wait again
  log "$1: rc=1; not started, $WRITER_SAID"
  return 1
}
skip() { RC[$1]=skip; log "$1: skipped - $2"; }

log "night run start (stream $CODEGRAPH_STREAM, codegraph $(git -C "$REPO" rev-parse --short HEAD), projects: $PROJECTS, steps:$STEPS)"
while systemctl --user is-active -q codegraph-clangd-index; do sleep 60; done

prof() { (cd "$REPO" && uv run --quiet cg-project "$@"); }
SCHEMA=$(cd "$REPO" && uv run --quiet python -c 'import codegraph_schema as s; print(s.SCHEMA_VERSION)')

# 1. sync: only when nothing local can be lost (rc 3 = left as is, not a failure)
sync_project() {
  local root=$1 policy=$2 target=$3 branch
  [[ -z "$(git -C "$root" status --porcelain --untracked-files=no)" ]] || { echo "local changes"; return 3; }
  if [[ $policy == pin ]]; then
    [[ "$(git -C "$root" rev-parse HEAD)" == "$(git -C "$root" rev-parse "$target^{commit}")" ]] \
      && { echo "at $target (pinned)"; return 0; }
    if ((DRY)); then echo "dry run: clean - would check out $target"; return 0; fi
    git -C "$root" checkout --quiet "$target" && git -C "$root" submodule update --init --recursive --quiet \
      && echo "checked out $target (pinned)"; return
  fi
  branch=$(git -C "$root" rev-parse --abbrev-ref HEAD)
  [[ "$branch" == "$target" ]] || { echo "not on $target ($branch)"; return 3; }
  if ((DRY)); then echo "dry run: clean on $target - would fast-forward to origin/$target"; return 0; fi
  # submodules follow the revision, or the build and the parse see the old ones (and the next
  # night's clean check sees them as local changes)
  git -C "$root" fetch --quiet origin "$target" && git -C "$root" merge --ff-only --quiet "origin/$target" \
    && git -C "$root" submodule update --init --recursive --quiet \
    && echo "now at $(git -C "$root" describe --tags --always)"
}

# What the database holds now, "<project> <run>" per line: another machine may have loaded since the
# records here were written. Not reachable: the records decide, and the load itself will say.
IN_DB=$(cd "$REPO" && timeout 60 uv run --quiet cg-pipeline loaded 2>/dev/null) || IN_DB=""
in_db() { [[ -z $IN_DB ]] || grep -qE "^$1 .*-$2\$" <<<"$IN_DB"; }

for P in $PROJECTS; do
  ROOT=$(prof "$P" root) || { skip "sync-$P" "no profile $P"; continue; }
  [[ -d "$ROOT/.git" ]] || { skip "sync-$P" "no checkout at $ROOT"; continue; }
  if want sync; then
    policy=$(prof "$P" sync.policy); target=$(prof "$P" sync.branch); [[ $policy == pin ]] && target=$(prof "$P" sync.ref)
    if ! step "sync-$P" sync_project "$ROOT" "$policy" "$target" && [[ ${RC[sync-$P]} == 3 ]]; then
      log "sync-$P: left as is ($(tail -1 "$OUT/sync-$P.log"))"
    fi
  else
    skip "sync-$P" "not selected"
  fi
  REV=$(git -C "$ROOT" rev-parse --short=10 HEAD)

  # 2. build
  BUILD_CMD=$(prof "$P" build)
  if ! want build; then
    skip "build-$P" "not selected"
  elif [[ -n "$BUILD_CMD" ]]; then
    build() { cd "$ROOT" && bash -c "$BUILD_CMD"; }
    step "build-$P" build
  else
    skip "build-$P" "nothing to build"
  fi

  # 3 + 4. extract and load. Two records per project: ST = "<rev> <schema>" loaded into the
  # database by a run here; EX = the same, extracted here (loaded or not), so a machine that
  # only extracts (PIPELINE_LOAD=no) does not parse the same revision again on every run.
  RUN="$RUNDIR/$(date +%F)-$P-$REV"
  ST=$(state_file "$P"); EX="$ST.extracted"
  # the flow settings are part of the state: a wider [flow] means a new extraction and load
  FLOW=$(echo "$(prof "$P" flow) $(prof "$P" flow.cpp_paths)" | xargs)
  NOW="$REV $SCHEMA${FLOW:+ flow:${FLOW// /,}}"
  # newest complete extraction of this revision (a folder with INCOMPLETE is a failed or
  # interrupted extraction: never loaded, since a load replaces the project in the database)
  newest_run() {
    local d w
    for w in "$RUNDIR" $([[ $RUNDIR == "$RUNS" ]] || echo "$RUNS"); do
      for d in $(ls -1d "$w/"*"-$P-$REV" 2>/dev/null | LC_ALL=C sort -r); do
        [[ -e $d/INCOMPLETE ]] || { echo "$d"; return 0; }
      done
    done
  }
  load_run() {  # load_run RUNDIR: load an extracted run (if load is selected), record it
    if ! want load; then skip "load-$P" "not selected"; return 0; fi
    if [[ -z "$1" ]]; then skip "load-$P" "no extracted run of $P $REV in $RUNS"; return 0; fi
    LOADRUN=$1; extra=(); [[ $P == freecad ]] && extra=(--lift-types --scan-types)
    load() { cd "$REPO" && uv run cg-load --run "$LOADRUN" "${extra[@]}"; }
    lock "load-$P" || return 0
    LOADED[$P]=$LOADRUN
    step "load-$P" load && ! ((DRY)) && echo "$NOW" > "$ST"
    return 0
  }
  fresh() { [[ "${FORCE_REINDEX:-0}" != 1 && -f "$1" && "$(cat "$1")" == "$NOW" ]]; }
  if [[ ${RC[build-$P]} != 0 && ${RC[build-$P]} != skip ]]; then
    skip "extract-$P" "build failed"; skip "load-$P" "build failed"
  elif ! want extract; then
    skip "extract-$P" "not selected"
    load_run "$(newest_run)"        # an explicit reload, even when this revision is loaded
  elif fresh "$ST" && in_db "$P" "$REV"; then
    skip "extract-$P" "$P $REV is already loaded (schema $SCHEMA; FORCE_REINDEX=1 to redo)"
    skip "load-$P" "nothing new"
  elif fresh "$EX" && [[ -n "$(newest_run)" ]]; then   # (its run folder gone: extract again)
    skip "extract-$P" "$P $REV is already extracted (schema $SCHEMA; FORCE_REINDEX=1 to redo)"
    load_run "$(newest_run)"
  else
    CPP=$(prof "$P" cpp); PY=$(prof "$P" python)
    # asked to parse again what was parsed today: a folder of its own, because the C++ extractor
    # keeps every file it finds (2026-12-12b-... sorts after 2026-12-12-...)
    if [[ ${FORCE_REINDEX:-0} == 1 && $WORK == "$CACHE" ]]; then
      RUN=$(cd "$REPO" && uv run --quiet cg-pipeline run-folder "$RUN") \
        || { RC[extract-$P]=1; log "extract-$P: rc=1; no run folder name"; skip "load-$P" "extraction failed"; continue; }
    fi
    extract() {
      [[ $WORK == "$CACHE" ]] || rm -rf "$RUN"   # a try: other code, so nothing to continue
      mkdir -p "$RUN" && touch "$RUN/INCOMPLETE" && cd "$REPO" \
        && { [[ -z "$CPP" ]] || uv run cg-extract-cpp --project "$P" --out "$RUN" --workers "${NIGHTLY_WORKERS:-6}"; } \
        && { [[ -z "$PY" ]] || uv run cg-extract-py --project "$P" --out "$RUN"; } \
        && uv run cg-extract-git --project "$P" --out "$RUN" \
        && rm -f "$RUN/INCOMPLETE"
    }
    if step "extract-$P" extract; then
      ((DRY)) || echo "$NOW" > "$EX"
      load_run "$RUN"
    else
      skip "load-$P" "extraction failed"
    fi
  fi
done

# 4b. boundary lift: rebuild :Boundary / :Endpoint and their links from every loaded run,
# after the loads (docs/boundaries.md); only when some project was loaded tonight
lifted=0; for k in "${!RC[@]}"; do [[ $k == load-* && ${RC[$k]} == 0 ]] && lifted=1; done
if ! want load; then
  skip boundaries "not selected (runs with load)"
elif ((lifted)); then
  lift_boundaries() { cd "$REPO" && uv run cg-lift-boundaries; }
  step boundaries lift_boundaries
else
  skip boundaries "nothing loaded"
fi

# 4b'. annotations: the overlay (proposals, trace-points) and its links to the facts, after the
# last load: loading any project deletes the links to its facts (trace-points sit on
# graphkit-core's blocks, which loaded after FreeCAD's load had linked them)
if ! want load; then
  skip annotations "not selected (runs with load)"
elif ((lifted)); then
  overlay() { cd "$REPO" && uv run cg-annotations load; }
  step annotations overlay
else
  skip annotations "nothing loaded"
fi

# 4c. structure: users, size and cluster of each FreeCAD source file (a load deletes them).
# Its own step: a failure here leaves the load recorded as done.
if ! want load; then
  skip structure "not selected (runs with load)"
elif [[ ${RC[load-freecad]:-} == 0 ]]; then
  structure() { cd "$REPO" && uv run cg-structure --project freecad; }
  step structure structure
else
  skip structure "FreeCAD was not loaded"
fi

# 4c'. lineage: where each kind of fact comes from (scan-sources/lineage.md), written to the graph
# and linked to every :Run (a load deletes its run's links). Its own step: a failure leaves the
# loads recorded as done.
if ! want load; then
  skip lineage "not selected (runs with load)"
elif ((lifted)); then
  lineage() { cd "$REPO" && uv run cg-scan-sources load; }
  step lineage lineage
else
  skip lineage "nothing loaded"
fi

# 4d. history: compare each run loaded tonight with the one before it, and write `since` on the
# loaded facts (a load deletes it). Its own step: a failure leaves the load recorded as done.
for P in $PROJECTS; do
  if [[ ${RC[load-$P]:-} == 0 && ${NIGHTLY_HISTORY:-yes} != yes ]]; then
    skip "history-$P" "kept on another machine: run \`pipeline.sh dates\` there"
  elif [[ ${RC[load-$P]:-} == 0 ]]; then
    history_of() { cd "$REPO" && uv run cg-history add "$1" && uv run cg-history stamp --project "$2"; }
    step "history-$P" history_of "${LOADED[$P]}" "$P"
  fi
done

# 4e. answers: ask the loaded graph the questions whose answers are known. Last, so that types,
# boundaries and dates are there. A failure is news about the graph, not about the load.
if ! want load; then
  skip answers "not selected (runs with load)"
elif ((lifted)) && [[ ${NIGHTLY_HISTORY:-yes} != yes ]]; then
  skip answers "some need the dates: asked by \`pipeline.sh dates\`"
elif ((lifted)); then
  answers() { cd "$REPO" && uv run cg-check-answers --details --json "$OUT/answers.json"; }
  step answers answers
else
  skip answers "nothing loaded"
fi

# 4f. findings: open-source analyzers over each project's checkout (cg-findings; brief
# 2026-12-17-open-source-analysis-base): ruff over Python, clang-tidy over C++ with the project's
# own checks (changed files first, then hot first, within NIGHTLY_FINDINGS_MINUTES). One
# step per project records the results in its ledger; findings-graph then writes them to the
# graph (a load deletes them). Every night, loaded or not. A failure is news about the tools.
FINDINGS="${NIGHTLY_FINDINGS:-freecad nodegraphqt graphkit-core qt-graphkit qt-graphkit-app linuxcnc openscad}"
if ! want findings; then
  for P in $FINDINGS; do skip "findings-$P" "not selected"; done; skip findings-graph "not selected"
else
  scanned=()
  for P in $FINDINGS; do
    scan_findings() {
      cd "$REPO" && uv run cg-findings scan --project "$1" --no-graph --out "$OUT/findings" \
        --jobs "${NIGHTLY_WORKERS:-6}" --minutes "${NIGHTLY_FINDINGS_MINUTES:-40}" \
        --max-files "${NIGHTLY_FINDINGS_FILES:-600}" --order "${NIGHTLY_FINDINGS_ORDER:-hot}"
    }
    if step "findings-$P" scan_findings "$P"; then scanned+=("$P"); fi
  done
  if ((${#scanned[@]})); then
    if lock findings-graph; then
      write_findings() { cd "$REPO" && uv run cg-findings write --project "$@"; }
      if step findings-graph write_findings "${scanned[@]}"; then
        # where the findings sit: areas, hottest files, important files carrying any (read-only)
        areas() { cd "$REPO" && uv run cg-findings areas --project "$@" --out "$OUT/findings/areas.txt"; }
        step findings-areas areas "${scanned[@]}"
      fi
    fi
  else
    skip findings-graph "no project scanned"
  fi
fi

# 5. post-run hooks (user's own, outside this repo): name order, each its own step
shopt -s nullglob
want hooks || { for hook in "$HOOKS"/*.sh; do skip "hook-$(basename "$hook" .sh)" "not selected"; done; HOOKS=/nonexistent; }
for hook in "$HOOKS"/*.sh; do
  want load && ! lock "hook-$(basename "$hook" .sh)" && continue   # a hook may write to it too
  [[ -x "$hook" ]] || { skip "hook-$(basename "$hook" .sh)" "not executable"; continue; }
  step "hook-$(basename "$hook" .sh)" env NIGHTLY_OUT="$OUT" CODEGRAPH_REPO="$REPO" "$hook"
done
shopt -u nullglob
writer_unlock   # the queue can take hours; a queued command that writes takes the lock itself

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
if want queue; then step queue run_queue; else skip queue "not selected"; fi

# 7. baseline tests (reuses the existing script; it writes ~/.cache/codegraph/baseline-<date>-<rev>)
if ! want baseline; then
  skip baseline "not selected"
elif [[ ${RC[build-freecad]:-} == 0 ]]; then
  step baseline "$REPO/scripts/unattended-baseline.sh" --run
else
  skip baseline "FreeCAD was not built"
fi

failed=$(for k in "${!RC[@]}"; do [[ ${RC[$k]} != 0 && ${RC[$k]} != skip && ${RC[$k]} != 3 ]] && echo "$k"; done | sort | tr '\n' ' ')
if [[ -n "$failed" ]]; then log "night run done; failed: ${failed% }"; else log "night run done; all steps ok or skipped"; fi
[[ -z "$failed" ]]
