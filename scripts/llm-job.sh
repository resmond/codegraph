#!/usr/bin/env bash
# Run LLM analysis jobs (experiments/llm-pilot-dag, later packages/llm-jobs) unattended on the
# machine that serves the model, and check them from anywhere (SSH, Remote Control on a phone).
#
#   scripts/llm-job.sh start <name> [--project P] [--dry-run] -- <command...>
#       runs <command> in this repository as a transient user unit llm-<name>-<time> that
#       survives closing the session and blocks sleep while it runs (where polkit allows). The project's checkout is
#       a worktree pinned at the revision the graph was loaded from
#       (~/.cache/codegraph/worktrees/<project>-<sha>, made or reused; the pipeline's own
#       checkout is left alone), passed to the job as CODEGRAPH_<P>_ROOT.
#   scripts/llm-job.sh status [N]       the last N jobs (default 8): state, exit, last output lines
#   scripts/llm-job.sh logs <unit> [-f] a job's output (journal)
#
# Job settings (optional): ~/.config/codegraph/llm.env, a 0600 file of VAR=value lines given to
# every job (e.g. LLM_URL, LLM_MODEL, ANTHROPIC_API_KEY). Never commit it; never print it.
# Records: whatever the job writes (the pilot: ~/.cache/codegraph/llm-runs/). State of each job:
# ~/.cache/codegraph/llm-jobs/<unit>.{job,exit,energy}.
# Energy: where the host runs hwlog (homelab tools/hwlog.py, the `hwlog` command), status shows
# this host's GPU and CPU-package energy over the job's time, and <unit>.energy keeps it (JSON)
# once the job ends. It is the whole host's draw, model server included; a model served by
# another machine is not in it.
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
STATE="$HOME/.cache/codegraph/llm-jobs"
TREES="$HOME/.cache/codegraph/worktrees"
ENVFILE="$HOME/.config/codegraph/llm.env"
export PATH="$HOME/.local/bin:$PATH"

usage() { sed -n '2,21p' "$0"; exit 2; }

energy_json() {  # $1 from, $2 to (ISO; empty = now): hwlog's summary as JSON, or nothing
  command -v hwlog >/dev/null || return 0
  hwlog summary --from "$1" ${2:+--to "$2"} --json 2>/dev/null || true
}

energy_line() {  # JSON on stdin -> one line: total Wh, hours, mean power per device
  local json
  json=$(cat)
  [[ -n $json ]] || return 0
  python3 - "$json" <<'EOF' 2>/dev/null || true
import json, sys
from datetime import datetime
s = json.loads(sys.argv[1])
h = (datetime.fromisoformat(s["to"]) - datetime.fromisoformat(s["from"])).total_seconds() / 3600
devs = ", ".join(
    "%s %.0f W" % (d, v["power_w"]["mean"]) for d, v in s["devices"].items() if "power_w" in v
)
seen = max((v["samples"] for v in s["devices"].values()), default=0) * 5 / 3600  # 5 s samples
part = "" if seen >= 0.9 * h else " (hwlog covered only %.2f h of it)" % seen
print("energy (this host): %.0f Wh over %.2f h%s; mean %s" % (s["energy_wh"], h, part, devs))
EOF
}

graph_rev() {  # loaded revision of a project, from its :Run node
  (cd "$HERE" && uv run --quiet python - "$1" <<'EOF'
import sys
from codegraph_store.settings import resolve
from neo4j import GraphDatabase
s = resolve()
with GraphDatabase.driver(s.uri, auth=s.credentials()) as d:
    recs = d.execute_query("MATCH (r:Run {project: $p}) RETURN r.rev AS rev", p=sys.argv[1],
                           routing_="r").records
print(recs[0]["rev"] if recs else "")
EOF
  )
}

project_root() {  # the pipeline's checkout of a project
  (cd "$HERE" && uv run --quiet python -c "
import sys; from codegraph_schema.projects import load_project; print(load_project(sys.argv[1]).root)" "$1")
}

pin_worktree() {  # $1 project, $2 revision -> prints the worktree path
  local project=$1 rev=$2 root sha path
  root=$(project_root "$project")
  sha=${rev##*-g}
  git -C "$root" rev-parse -q --verify "$sha^{commit}" >/dev/null \
    || git -C "$root" fetch -q origin >&2
  sha=$(git -C "$root" rev-parse --verify "$sha^{commit}")
  path="$TREES/$project-${sha:0:12}"
  if [[ ! -d $path ]]; then
    mkdir -p "$TREES"
    git -C "$root" worktree add -q --detach "$path" "$sha" >&2
  fi
  [[ -z "$(git -C "$path" status --porcelain --untracked-files=no)" ]] \
    || { echo "worktree $path has local changes; refusing" >&2; exit 1; }
  echo "$path"
}

start() {
  local name="" project=freecad dry=0
  while (($#)); do
    case "$1" in
      --project) project=$2; shift 2 ;;
      --dry-run) dry=1; shift ;;
      --) shift; break ;;
      -*) echo "unknown option $1" >&2; usage ;;
      *) [[ -z $name ]] || usage; name=$1; shift ;;
    esac
  done
  [[ -n $name && $# -gt 0 ]] || usage
  [[ $name =~ ^[a-z0-9][a-z0-9-]*$ ]] || { echo "name: lower-case letters, digits, '-'" >&2; exit 2; }
  if [[ -f $ENVFILE && -n "$(find "$ENVFILE" -perm /077)" ]]; then
    echo "$ENVFILE is readable by others; chmod 600 it first" >&2; exit 1
  fi
  local rev wt var unit
  rev=$(graph_rev "$project")
  [[ -n $rev ]] || { echo "no :Run for project $project in the graph" >&2; exit 1; }
  var="CODEGRAPH_$(tr 'a-z-' 'A-Z_' <<<"$project")_ROOT"
  unit="llm-$name-$(date +%Y%m%d-%H%M%S)"
  if ((dry)); then
    echo "would run as $unit in $HERE: $*"
    echo "  $project at graph revision $rev, worktree under $TREES (made if missing)"
    echo "  env file: $ENVFILE ($([[ -f $ENVFILE ]] && echo present || echo absent))"
    return
  fi
  wt=$(pin_worktree "$project" "$rev")
  mkdir -p "$STATE"
  printf 'unit=%s\nstarted=%s\nproject=%s\nrevision=%s\nroot=%s\ncommand=%s\n' \
    "$unit" "$(date -Is)" "$project" "$rev" "$wt" "$*" >"$STATE/$unit.job"
  local inhibit=(systemd-inhibit --what=sleep:idle --who=codegraph --why="codegraph LLM job $name")
  if ! "${inhibit[@]}" true 2>/dev/null; then
    # polkit refuses sleep inhibitors outside a seat (e.g. over SSH); hosts that must not sleep
    # mask it instead (intel-beast: deliberate suspend only)
    echo "note: cannot block sleep from this session; the job runs without an inhibitor"
    inhibit=()
  fi
  systemd-run --user --unit="$unit" --collect --same-dir -p Nice=5 \
    -p "EnvironmentFile=-$ENVFILE" -E "$var=$wt" -E "PATH=$PATH" \
    "${inhibit[@]}" "$HERE/scripts/llm-job.sh" _run "$STATE/$unit" "$@"
  echo "started $unit ($project at $rev)"
  echo "follow: $0 logs $unit -f    overview: $0 status"
}

run_inner() {  # _run <state prefix> <command...>: run, then record the exit status
  local prefix=$1; shift
  local rc=0
  "$@" || rc=$?
  local ended started
  ended=$(date -Is)
  printf 'exit=%s\nended=%s\n' "$rc" "$ended" >"$prefix.exit"
  started=$(sed -n 's/^started=//p' "$prefix.job")
  energy_json "$started" "$ended" >"$prefix.energy"
  [[ -s $prefix.energy ]] || rm -f "$prefix.energy"
  exit "$rc"
}

status() {
  local n=${1:-8} f unit state
  [[ -d $STATE ]] || { echo "no jobs yet"; return; }
  for f in $(ls -t "$STATE"/*.job 2>/dev/null | head -n "$n"); do
    unit=$(sed -n 's/^unit=//p' "$f")
    if [[ -f ${f%.job}.exit ]]; then
      state="done, exit $(sed -n 's/^exit=//p' "${f%.job}.exit") at $(sed -n 's/^ended=//p' "${f%.job}.exit" | cut -c1-16)"
    elif systemctl --user is-active -q "$unit"; then
      state="running since $(sed -n 's/^started=//p' "$f" | cut -c1-16)"
    else
      state="stopped (no exit recorded)"
    fi
    echo "$unit: $state"
    echo "  $(sed -n 's/^command=//p' "$f" | cut -c1-110)"
    if [[ -f ${f%.job}.energy ]]; then
      energy_line <"${f%.job}.energy" | sed 's/^/  /'
    elif [[ $state == running* ]]; then
      energy_json "$(sed -n 's/^started=//p' "$f")" "" | energy_line | sed 's/^/  /'
    fi
    journalctl --user -u "$unit" -n 2 -o cat --no-pager 2>/dev/null | cut -c1-110 | sed 's/^/  | /'
  done
}

logs() {
  [[ $# -ge 1 ]] || usage
  journalctl --user -u "$1" -o cat --no-pager "${@:2}"
}

case "${1:-}" in
  start) shift; start "$@" ;;
  status) shift; status "$@" ;;
  logs) shift; logs "$@" ;;
  _run) shift; run_inner "$@" ;;
  *) usage ;;
esac
