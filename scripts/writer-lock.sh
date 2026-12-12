# Sourced by nightly.sh and load-rehearsal.sh: hold the database's writer lock (cg-lock,
# packages/store lock.py) for several steps. Needs $REPO.
#   writer_lock WHAT WAIT_MINUTES LOGDIR   0: held, and the steps' commands know it
#                                          1: not held; $WRITER_SAID says why
#   writer_unlock
writer_lock() {
  [[ -z ${CODEGRAPH_WRITER:-} ]] || return 0   # taken by whatever started this
  local ready="$3/writer-lock.ready" log="$3/writer-lock.log" token said
  token=$(cat /proc/sys/kernel/random/uuid); rm -f "$ready"
  # The holder lives until file descriptor 8 closes: also when this script is killed.
  exec 8> >(cd "$REPO" && exec uv run --quiet cg-lock hold --token "$token" --ready "$ready" \
              --wait "$2" --what "$1" > "$log" 2>&1 9>&-)
  WRITER_PID=$!
  until [[ -s $ready ]]; do
    if ! kill -0 "$WRITER_PID" 2>/dev/null && [[ ! -s $ready ]]; then
      WRITER_SAID="no lock: $(tail -1 "$log" | cut -c1-160)"; exec 8>&-; return 1
    fi
    sleep 0.2
  done
  said=$(<"$ready")
  [[ $said == held ]] || { WRITER_SAID="${said#busy }"; exec 8>&-; return 1; }
  export CODEGRAPH_WRITER=$token
}
writer_unlock() {
  [[ -n ${WRITER_PID:-} && -n ${CODEGRAPH_WRITER:-} ]] || return 0
  exec 8>&-; wait "$WRITER_PID" 2>/dev/null
  unset CODEGRAPH_WRITER WRITER_PID
}
