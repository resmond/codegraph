#!/usr/bin/env bash
# Build and test a FreeCAD worktree (a proposal branch) beside the main checkout, without
# touching the main tree or its build - the "verify" step of the supervised refactor loop.
#
#   scripts/build-worktree.sh <worktree> --tests Material [--until configure]
#   scripts/build-worktree.sh <worktree> --tests OpenSCAD --py-test TestOpenSCADApp \
#       --param 'Mod/OpenSCAD:openscadexecutable=/path/to/openscad'
#
#   1. submodules  cloned from the main checkout's copies (no download; coin's own nested
#                  submodules may still be fetched)
#   2. configure   cmake --preset conda-linux-release in the worktree (its own build/release),
#                  with the main checkout's pixi environment
#   3. build       cmake --build, at nice 10
#   4. tests       the module's C++ gtest binary (skipped when the module has none) and
#                  FreeCADCmd -t Test<Module>sApp (--py-test names another test, e.g. OpenSCAD's
#                  TestOpenSCADApp), on the worktree build AND the main build, so the result is
#                  a before/after comparison. Each run has a fresh FreeCAD user home; --param
#                  'Group/Path:Key=text' (repeatable) sets a string preference in it first.
# Results: ~/.cache/codegraph/worktree-builds/<date>-<worktree>/ (summary.txt + one log per step).
set -uo pipefail
MAIN="${FREECAD_SRC:-$(uv run --project "$(dirname "$0")/.." --quiet cg-project freecad root)}"   # main checkout
WT="" MODULE="" UNTIL="" PYTEST="" PARAMS=()
while (($#)); do
  case "$1" in
    --tests) MODULE="$2"; shift ;;
    --py-test) PYTEST="$2"; shift ;;
    --param) [[ "$2" == *:*=* ]] || { echo "--param is 'Group/Path:Key=text'" >&2; exit 2; }
             PARAMS+=("$2"); shift ;;
    --until) UNTIL="$2"; shift ;;
    -*) echo "unknown option $1" >&2; exit 2 ;;
    *) WT="$(realpath "$1")" ;;
  esac; shift
done
[[ -n "$WT" && -e "$WT/.git" ]] || { sed -n '2,20p' "$0"; exit 2; }
[[ "$(git -C "$WT" rev-parse --path-format=absolute --git-common-dir)" == "$(git -C "$MAIN" rev-parse --path-format=absolute --git-common-dir)" ]] \
  || { echo "$WT is not a worktree of $MAIN" >&2; exit 2; }
[[ "$WT" != "$(realpath "$MAIN")" ]] || { echo "refusing to build the main checkout" >&2; exit 2; }

OUT="$HOME/.cache/codegraph/worktree-builds/$(date +%F)-$(basename "$WT")"
mkdir -p "$OUT"
SUMMARY="$OUT/summary.txt"
log() { echo "$(date '+%F %T') $*" | tee -a "$SUMMARY"; }
in_env() { pixi run --manifest-path "$MAIN/pixi.toml" bash -c "$1"; }   # main's pixi env
export CFLAGS="" CXXFLAGS="" DEBUG_CFLAGS="" DEBUG_CXXFLAGS=""          # as pixi's configure task
log "worktree $WT at $(git -C "$WT" log --oneline -1) (branch $(git -C "$WT" rev-parse --abbrev-ref HEAD))"
log "main     $MAIN at $(git -C "$MAIN" log --oneline -1)"

# 1. submodules from the main checkout (local config only; .gitmodules is not changed)
submodules() {
  git -C "$MAIN" config --file .gitmodules --get-regexp '^submodule\..*\.path$' |
  while read -r key path; do
    name=${key#submodule.}; name=${name%.path}
    git -C "$WT" config "submodule.$name.url" "$MAIN/$path"
  done
  git -C "$WT" -c protocol.file.allow=always submodule update --init --recursive
}
submodules > "$OUT/submodules.log" 2>&1; rc=$?
log "submodules rc=$rc ($(git -C "$WT" submodule status --recursive | wc -l) checked out)"
((rc == 0)) || exit 1

# 2. configure
in_env "cd '$WT' && cmake --preset conda-linux-release" > "$OUT/configure.log" 2>&1; rc=$?
log "configure rc=$rc: $(tail -1 "$OUT/configure.log" | cut -c1-120)"
((rc == 0)) || exit 1
[[ "$UNTIL" == configure ]] && { log "stopped after configure (--until configure)"; exit 0; }

# 3. build
t0=$SECONDS
in_env "cd '$WT' && nice -n 10 cmake --build build/release" > "$OUT/build.log" 2>&1; rc=$?
log "build rc=$rc ($(( (SECONDS - t0) / 60 )) min): $(tail -1 "$OUT/build.log" | cut -c1-120)"
((rc == 0)) || exit 1
[[ -n "$MODULE" ]] || { log "no --tests given"; exit 0; }

# 4. tests: the worktree build, then the main build (before/after)
run_tests() {  # run_tests LABEL CHECKOUT
  local label=$1 tree=$2 home cpp=0 p set=""
  home=$(mktemp -d)
  if [[ -x "$tree/build/release/tests/${MODULE}_tests_run" ]]; then
    in_env "'$tree/build/release/tests/${MODULE}_tests_run' --gtest_brief=1" \
      > "$OUT/cpp-$label.log" 2>&1; cpp=$?
    log "tests $label: C++ rc=$cpp $(grep -E '^\[  (PASSED|FAILED)  \]' "$OUT/cpp-$label.log" | tr '\n' ' ')"
  else
    log "tests $label: no C++ tests for $MODULE"
  fi
  for p in "${PARAMS[@]}"; do  # Group/Path:Key=text -> one SetString each
    set+="FreeCAD.ParamGet('User parameter:BaseApp/Preferences/${p%%:*}').SetString('$(k=${p#*:}; echo "${k%%=*}")', '${p#*=}'); "
  done
  [[ -z "$set" ]] || in_env "cd '$tree' && FREECAD_USER_HOME='$home' build/release/bin/FreeCADCmd \
    -c \"import FreeCAD; $set\"" > "$OUT/param-$label.log" 2>&1
  in_env "cd '$tree' && QT_QPA_PLATFORM=offscreen FREECAD_USER_HOME='$home' timeout 1200 \
    build/release/bin/FreeCADCmd -t ${PYTEST:-Test${MODULE}sApp}" > "$OUT/py-$label.log" 2>&1; local py=$?
  rm -rf "$home"
  log "tests $label: Python rc=$py $(grep -E '^(Ran [0-9]+ tests|OK|FAILED)' "$OUT/py-$label.log" | tr '\n' ' ')"
  return $((cpp || py))
}
run_tests worktree "$WT"; wt=$?
run_tests main "$MAIN"; mn=$?
log "result: worktree tests rc=$wt, main tests rc=$mn$( ((wt == 0 && mn == 0)) && echo ' - both pass')"
((wt == 0))
