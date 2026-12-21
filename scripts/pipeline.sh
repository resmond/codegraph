#!/usr/bin/env bash
# One entry point for full and partial pipeline runs (docs/running-the-pipeline.md). A thin
# wrapper around scripts/nightly.sh, which does the work: NIGHTLY_STEPS selects its steps.
#
#   scripts/pipeline.sh status                     project checkouts (branch, head, clean,
#                                                  ahead/behind), loaded revisions, last runs,
#                                                  Neo4j connection, running units, disk
#   scripts/pipeline.sh setup [--dry-run]          one-time: configure FreeCAD + OpenSCAD build dirs
#   scripts/pipeline.sh sync [project...] [--dry-run]
#                                                  fast-forward this repository (clean, on its
#                                                  branch), then sync the project checkouts
#   scripts/pipeline.sh refresh full [--dry-run] [--bg]
#                                                  sync, build, extract, load and post-run hooks
#   scripts/pipeline.sh refresh <project...> [--stage sync|build|extract|load|hooks] [--dry-run] [--bg]
#                                                  from a stage on (default build): build =
#                                                  build+extract+load, extract = extract+load
#                                                  (re-parses even an already loaded revision),
#                                                  load = reload the newest extracted run,
#                                                  hooks = post-run hooks only
#   scripts/pipeline.sh check all|<project...> [--stage ...]
#                                                  what publish would do now: walks the steps,
#                                                  changes nothing (refresh --dry-run)
#   scripts/pipeline.sh try all|<project...> [--stage sync|build|extract|load] [--dry-run] [--bg]
#                                                  really build, extract and load, but into the
#                                                  try database; the main one, its run folders
#                                                  and its records are not touched
#   scripts/pipeline.sh publish all|<project...> [--stage ...] [--dry-run] [--bg]
#                                                  load into the main database, now: `refresh`
#                                                  (all = full) that first brings this repository
#                                                  up to date, and refuses on a machine that may
#                                                  not load instead of leaving the load out
#   scripts/pipeline.sh dates [--from HOST]        on the machine that keeps the history: date the
#                                                  facts that another machine (HOST) has loaded
#   ... --on HOST                                  (status, sync, refresh, check, try, publish) do it on
#                                                  another machine over SSH and follow it; `try` sends
#                                                  this checkout's code along as it is now,
#                                                  uncommitted changes included
# --bg  runs it as a transient user unit (pipeline-<time>) that survives closing the terminal
#       or SSH session and blocks sleep while it runs (where allowed); follow: journalctl --user -fu pipeline-<time>
#
# Every command works for one stream: CODEGRAPH_STREAM=<stream> (codegraph_schema/streams.py);
# --on HOST runs it for the stream of the same name there.
# Settings (optional): ~/.config/codegraph/pipeline.env, a shell file of variables:
#   NIGHTLY_PROJECTS  projects (default: the stream's night projects)
#   NIGHTLY_WORKERS   cg-extract-cpp workers (default 6)
#   NIGHTLY_HISTORY   no = another machine keeps the history ledgers (cg-history; default yes)
#   PIPELINE_LOAD     no = never run load on this machine (default yes); see "One writer at a time"
#   TRY_NEO4J_URI, TRY_NEO4J_AUTH_COMMAND   the database `try` loads into (nothing in it is kept)
# Results: <work>/pipeline-<time>/ (the stream's work folder; summary.txt, one log per step); a --bg run's
# own output is in its unit's journal.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
[[ -n ${CODEGRAPH_STREAM:-} ]] \
  || { echo "pipeline.sh: name the stream: CODEGRAPH_STREAM=<stream> $0 $*" >&2; exit 2; }
export CODEGRAPH_STREAM
CONF="${CODEGRAPH_PIPELINE_ENV:-$HOME/.config/codegraph/pipeline.env}"
# shellcheck source=/dev/null
[[ -f $CONF ]] && source "$CONF"
export PATH="$HOME/.pixi/bin:$HOME/.local/bin:$PATH"
stream() { (cd "$REPO" && uv run --quiet cg-stream "$@"); }
CACHE="$(stream path work)"   # set -e: a broken stream stops here
RUNS="$(stream path runs)"
PROJECTS="${NIGHTLY_PROJECTS:-$(stream projects)}"
WORKERS="${NIGHTLY_WORKERS:-6}"
LOAD="${PIPELINE_LOAD:-yes}"

usage() { awk 'NR > 1 && !/^#/ {exit} NR > 1' "$0" | sed 's/^# \{0,1\}//'; exit 2; }
ON=""; REST=()   # --on HOST: hand everything else to the other machine
while (( $# )); do case "$1" in
  --on) ON=${2:-}; [[ -n $ON ]] || { echo "--on needs a host" >&2; exit 2; }; shift ;;
  *) REST+=("$1") ;;
esac; shift; done
if [[ -n $ON ]]; then cd "$REPO" && NIGHTLY_HISTORY="${NIGHTLY_HISTORY:-yes}" exec uv run --quiet cg-pipeline on "$ON" -- "${REST[@]}"; fi
set -- "${REST[@]}"
CMD=${1:-}; [[ -n $CMD ]] || usage; shift
DRY=0; BG=0; STAGE=""; FROM=""; ARGS=()
while (( $# )); do case "$1" in
  --dry-run) DRY=1 ;;
  --bg) BG=1 ;;
  --stage) STAGE=${2:-}; shift ;;
  --from) FROM=${2:-}; shift ;;
  -h|--help) usage ;;
  -*) echo "Unknown option: $1" >&2; exit 2 ;;
  *) ARGS+=("$1") ;;
esac; shift; done

prof() { (cd "$REPO" && uv run --quiet cg-project "$@"); }
running() { systemctl --user list-units --type=service --state=active --no-legend 'pipeline-*' 'codegraph-nightly*' 2>/dev/null | awk '{print $1}'; }
state_file() { [[ $1 == freecad ]] && echo "$CACHE/nightly.state" || echo "$CACHE/nightly-$1.state"; }

repo_line() {  # repo_line LABEL DIR
  local dir=$2 br dirty ab
  [[ -d $dir/.git || -f $dir/.git ]] || { printf '  %-12s %s: no checkout\n' "$1" "$dir"; return 0; }
  br=$(git -C "$dir" symbolic-ref -q --short HEAD || echo "($(git -C "$dir" describe --tags --always))")
  dirty=$([[ -n "$(git -C "$dir" status --porcelain --untracked-files=no)" ]] && echo " DIRTY" || true)
  ab=$(git -C "$dir" rev-list --left-right --count '@{u}...HEAD' 2>/dev/null | awk '{ if ($1||$2) printf " behind %d ahead %d", $1, $2 }' || true)
  printf '  %-12s %-20s %s%s%s  %s\n' "$1" "$br" "$(git -C "$dir" log -1 --format='%h %cs')" "$dirty" "$ab" "$dir"
}

# ------------------------------------------------------------------------------------- status
status() {
  echo "== pipeline status ($(date '+%F %T'))"
  echo "-- checkouts (no fetch: ahead/behind against the last fetched upstream)"
  repo_line codegraph "$REPO"
  local p
  for p in $PROJECTS; do repo_line "$p" "$(prof "$p" root)"; done
  echo "-- loaded by a run on this machine (revision schema)"
  for p in $PROJECTS; do printf '  %-12s %s\n' "$p" "$(cat "$(state_file "$p")" 2>/dev/null || echo never)"; done
  echo "-- last runs"
  local d n=0
  for d in $(ls -1dt "$CACHE"/pipeline-* "$CACHE"/nightly-20* 2>/dev/null); do
    [[ -f $d/summary.txt ]] || continue
    printf '  %-32s %s\n' "$(basename "$d")" "$(tail -1 "$d/summary.txt" | cut -c21-120)"
    (( ++n < 5 )) || break
  done
  (( n )) || echo "  none"
  echo "-- extracted runs: $(ls -1d "$RUNS"/* 2>/dev/null | wc -l) ($(du -sh "$RUNS" 2>/dev/null | cut -f1 || echo 0))"
  echo "-- load: $( [[ $LOAD == yes ]] && echo on || echo "off (PIPELINE_LOAD=$LOAD in $CONF)")"
  echo "-- Neo4j: $(cd "$REPO" && timeout 20 uv run --quiet cg-config 2>&1 | head -1)"
  echo "-- $(cd "$REPO" && timeout 20 uv run --quiet cg-lock status 2>/dev/null || echo "writer: not known (no connection)")"
  echo "-- running: $(running | tr '\n' ' ')$( [[ -z "$(running)" ]] && echo none)"
  echo "-- linger: $(loginctl show-user "$USER" -p Linger --value 2>/dev/null || echo '?') (no = a --bg run stops when you log out of every session)"
  echo "-- disk free in ~: $(df -h --output=avail "$HOME" | tail -1 | tr -d ' ')"
}

# --------------------------------------------------------------------------------------- setup
setup() {  # one-time configure of each build directory (docs/projects.md); the build steps
           # (pixi build-release, ninja) only build an already configured directory
  local p dir rc=0 cfg
  for p in $PROJECTS; do
    dir=$(prof "$p" root)
    case $p in
      freecad)   # configure-release also initializes the submodules (pixi task "initialize")
        cfg=(pixi run configure-release) ;;
      openscad)
        cfg=(cmake -S "$dir" -B "$dir/build/release" -G Ninja -DCMAKE_BUILD_TYPE=Release
          -DCMAKE_C_COMPILER=clang-21 -DCMAKE_CXX_COMPILER=clang++-21
          -DCMAKE_EXPORT_COMPILE_COMMANDS=ON -DEXPERIMENTAL=ON -DENABLE_TESTS=OFF) ;;
      *) echo "$p: nothing to configure"; continue ;;
    esac
    [[ -d $dir/.git ]] || { echo "$p: no checkout at $dir"; rc=1; continue; }
    if [[ -f $dir/build/release/build.ninja ]]; then echo "$p: $dir/build/release is configured"; continue; fi
    echo "$p: (in $dir) ${cfg[*]}"
    (( DRY )) && { echo "  dry run: not configured"; continue; }
    if (cd "$dir" && "${cfg[@]}"); then echo "$p: configured; the next build step builds it."
    else echo "$p: configure FAILED"; rc=1; fi
  done
  return $rc
}

# ---------------------------------------------------------------------------------------- sync
sync_self() {  # fast-forward this repository, so a run uses the current pipeline code
  local br
  br=$(git -C "$REPO" symbolic-ref -q --short HEAD) || { echo "  codegraph: detached - left as is"; return 0; }
  [[ -z "$(git -C "$REPO" status --porcelain --untracked-files=no)" ]] || { echo "  codegraph: local changes - left as is"; return 0; }
  if (( DRY )); then echo "  codegraph: clean on $br - would fast-forward and uv sync"; return 0; fi
  if git -C "$REPO" pull --ff-only --quiet; then
    echo "  codegraph: at $(git -C "$REPO" log -1 --format='%h %s' | cut -c1-70)"
    (cd "$REPO" && uv sync --quiet) || echo "  codegraph: uv sync FAILED"
  else
    echo "  codegraph: fast-forward FAILED (diverged?) - left as is"
  fi
}

# --------------------------------------------------------------------------------- run nightly
run_steps() {  # run_steps "<steps>" "<projects>"
  local steps="" s dropped=""
  for s in $1; do
    if [[ $s == load && $LOAD != yes ]]; then dropped=load; else steps+="${steps:+ }$s"; fi
  done
  [[ -n $dropped ]] && echo "note: load dropped - PIPELINE_LOAD=$LOAD in $CONF"
  [[ -n $steps ]] || { echo "Nothing left to run."; return 1; }
  local base out n=1; base="$CACHE/${PIPELINE_RUN:-pipeline-$(date +%Y%m%d-%H%M%S)}"; out=$base
  while [[ -e $out || -e $out-dry ]]; do out="$base-$((++n))"; done   # two runs in one second
  (( DRY )) && out+=-dry   # nightly.sh appends -dry itself; this is where it will be
  echo "== steps: $steps | projects: $2 | workers: $WORKERS | results: $out"
  local a=(run) rc=0; (( DRY )) && a+=(--dry-run)
  NIGHTLY_HISTORY="${NIGHTLY_HISTORY:-yes}" NIGHTLY_STEPS="$steps" NIGHTLY_PROJECTS="$2" NIGHTLY_WORKERS="$WORKERS" \
    NIGHTLY_OUT="${out%-dry}" "$REPO/scripts/nightly.sh" "${a[@]}" || rc=$?
  echo "== summary ($out/summary.txt)"; cut -c12- "$out/summary.txt" 2>/dev/null | grep -v ': start$' || true
  return $rc
}

# ------------------------------------------------------------------------------------------ bg
in_background() {  # re-run this command as a transient user unit
  [[ -z "$(running)" ]] || { echo "Already running: $(running | tr '\n' ' ') - wait, or stop it." >&2; exit 1; }
  local unit; unit="pipeline-$(date +%Y%m%d-%H%M%S)"
  local re=("$REPO/scripts/pipeline.sh" "$CMD" "${ARGS[@]}")
  [[ -n $STAGE ]] && re+=(--stage "$STAGE"); (( DRY )) && re+=(--dry-run)
  local envs=(-E "PIPELINE_RUN=$unit") v   # the settings this shell was given, which a user unit would not inherit
  for v in CODEGRAPH_STREAM CODEGRAPH_STREAMS CODEGRAPH_PIPELINE_ENV NIGHTLY_HISTORY NIGHTLY_LOCK_WAIT NIGHTLY_HOOKS NIGHTLY_PROJECTS NIGHTLY_WORKERS PIPELINE_LOAD \
           TRY_NEO4J_URI TRY_NEO4J_AUTH_COMMAND NEO4J_URI NEO4J_DATABASE NEO4J_USER NEO4J_AUTH_COMMAND FORCE_REINDEX; do
    [[ -n ${!v:-} ]] && envs+=(-E "$v=${!v}")
  done
  systemd-run --user --unit="$unit" --collect --same-dir -p Nice=5 "${envs[@]}" \
    "$REPO/scripts/no-sleep.sh" "${re[@]}"
  echo "started $unit; follow: journalctl --user -fu $unit   (or: $0 status)"
  [[ "$(loginctl show-user "$USER" -p Linger --value 2>/dev/null)" == yes ]] \
    || echo "note: linger is off - the run stops if you log out of every session (sudo loginctl enable-linger $USER)"
}

# ---------------------------------------------------------------------------------------- main
check_projects() {
  local p
  for p in "$@"; do [[ " $PROJECTS " == *" $p "* ]] || { echo "Unknown project: $p (configured: $PROJECTS)" >&2; exit 2; }; done
}
case "$CMD" in
  status) status ;;
  setup) setup ;;
  sync)
    check_projects "${ARGS[@]}"
    (( BG )) && { in_background; exit 0; }
    echo "== this repository"; sync_self
    run_steps "sync" "${ARGS[*]:-$PROJECTS}" ;;
  dates) cd "$REPO" && exec uv run --quiet cg-pipeline dates ${FROM:+--from "$FROM"} ;;
  refresh|publish|check)
    if [[ $CMD == check ]]; then
      DRY=1; BG=0
      if [[ ${ARGS[0]:-} == all ]]; then
        [[ -n $STAGE ]] && ARGS=($PROJECTS) || ARGS=(full)
      fi
    fi
    if [[ $CMD == publish ]]; then
      (( ${#ARGS[@]} )) || { echo "publish what? all, or project name(s): $PROJECTS" >&2; exit 2; }
      [[ $LOAD == yes ]] || { echo "refused: this machine may not load the main database (PIPELINE_LOAD=$LOAD in $CONF)" >&2; exit 1; }
      [[ ${STAGE:-} != hooks ]] || { echo "publish always loads: --stage sync|build|extract|load" >&2; exit 2; }
      (( BG )) && { in_background; exit 0; }
      if [[ ${ARGS[0]} == all ]]; then
        [[ -n $STAGE ]] && ARGS=($PROJECTS) || ARGS=(full)
      fi
      [[ ${ARGS[0]} == full ]] || { echo "== this repository"; sync_self; }   # full does it itself
    fi
    (( ${#ARGS[@]} )) || { echo "$CMD what? $( [[ $CMD == check ]] && echo all || echo full), or project name(s): $PROJECTS" >&2; exit 2; }
    if [[ ${ARGS[0]} == full ]]; then
      [[ -z $STAGE ]] || { echo "--stage is for project refreshes; full runs every stage" >&2; exit 2; }
      (( BG )) && { in_background; exit 0; }
      echo "== this repository"; sync_self
      run_steps "sync build extract load hooks" "$PROJECTS"
    else
      check_projects "${ARGS[@]}"
      case "${STAGE:-build}" in
        sync)    steps="sync build extract load" ;;
        build)   steps="build extract load" ;;
        extract) steps="extract load"; export FORCE_REINDEX=1 ;;   # asked for: re-parse even if loaded
        load)    steps="load" ;;
        hooks)   steps="hooks" ;;
        *) echo "Unknown stage: $STAGE (sync|build|extract|load|hooks)" >&2; exit 2 ;;
      esac
      (( BG )) && { in_background; exit 0; }
      run_steps "$steps" "${ARGS[*]}"
    fi ;;
  try)
    (( ${#ARGS[@]} )) || { echo "try what? all, or project name(s): $PROJECTS" >&2; exit 2; }
    [[ ${ARGS[0]} == all ]] && WHAT="$PROJECTS" || { check_projects "${ARGS[@]}"; WHAT="${ARGS[*]}"; }
    case "${STAGE:-build}" in
      sync)    steps="sync build extract load" ;;
      build)   steps="build extract load" ;;
      extract) steps="extract load" ;;
      load)    steps="load" ;;
      *) echo "Unknown stage for try: $STAGE (sync|build|extract|load)" >&2; exit 2 ;;
    esac
    (( BG )) && { in_background; exit 0; }
    # From here every command sees the try database and nothing else.
    unset NEO4J_PASSWORD NEO4J_USER NEO4J_DATABASE
    export NEO4J_URI="${TRY_NEO4J_URI:?no try database: set TRY_NEO4J_URI in $CONF}"
    export NEO4J_AUTH_COMMAND="${TRY_NEO4J_AUTH_COMMAND:?set TRY_NEO4J_AUTH_COMMAND in $CONF}"
    export NIGHTLY_WORK="$CACHE/try" FORCE_REINDEX=1 LOAD=yes
    mkdir -p "$NIGHTLY_WORK/runs"
    (cd "$REPO" && uv run --quiet cg-pipeline try-check $( (( DRY )) && echo --dry-run))
    rc=0; run_steps "$steps" "$WHAT" || rc=$?
    (( DRY )) || (cd "$REPO" && uv run --quiet cg-pipeline try-prune "$NIGHTLY_WORK/runs")
    exit $rc ;;
  *) usage ;;
esac
