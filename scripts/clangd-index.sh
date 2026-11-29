#!/usr/bin/env bash
# Build clangd's background index of FreeCAD (scripts/clangd-index.py) as a user service that
# blocks sleep and survives closing VS Code. Index: ~/src/FreeCAD/build/release/.cache/clangd.
# Usage: scripts/clangd-index.sh [jobs]   (default 8 of 16 threads; clangd runs them at low priority)
#   Watch:  tail -f ~/.cache/codegraph/clangd-index.log
#   Stop:   systemctl --user stop codegraph-clangd-index   (rerun to resume: indexed files are skipped)
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
JOBS="${1:-8}"
LOG="$HOME/.cache/codegraph/clangd-index.log"
mkdir -p "$(dirname "$LOG")"
systemd-run --user --unit=codegraph-clangd-index --collect \
  --working-directory="$HOME/src/FreeCAD" \
  -p Nice=10 -p MemoryHigh=12G \
  systemd-inhibit --what=sleep:idle --who=codegraph --why="clangd index of FreeCAD" \
  python3 -I "$REPO/scripts/clangd-index.py" --jobs "$JOBS" --log "$LOG"
echo "started codegraph-clangd-index (-j=$JOBS); progress: tail -f $LOG"
