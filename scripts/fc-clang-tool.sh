#!/usr/bin/env bash
# Run clang-tidy-21 or clang-include-cleaner-21 on FreeCAD sources with the same include setup
# as cg-extract-cpp (Toolchain.base_args: the pixi compiler's resource dir and search list,
# which the standalone tools don't read from the conda .cfg). Without it, Boost etc. aren't found.
# Usage (paths relative to ~/src/FreeCAD, or absolute):
#   scripts/fc-clang-tool.sh tidy --checks='-*,modernize-use-override' src/App/Document.cpp
#   scripts/fc-clang-tool.sh include-cleaner --print=changes src/App/Document.cpp
# Report-only unless you pass --fix (tidy) or --edit (include-cleaner).
set -euo pipefail
FREECAD="${FREECAD:-$HOME/src/FreeCAD}"
case "${1:-}" in
  tidy) tool=clang-tidy-21 ;;
  include-cleaner) tool=clang-include-cleaner-21 ;;
  *) sed -n '2,8p' "$0" >&2; exit 2 ;;
esac
shift
mapfile -t extra < <(uv run --project "$(dirname "$0")/.." --quiet python -c "
from pathlib import Path
from codegraph_extract_cpp.toolchain import Toolchain
fc = Path('$FREECAD')
for a in Toolchain(fc, fc / 'build/release').base_args():
    print('--extra-arg=' + a)")
cd "$FREECAD"
exec "$tool" -p build/release "${extra[@]}" "$@"
