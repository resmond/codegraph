#!/usr/bin/env bash
# clangd 21.1.8 set up for FreeCAD: uses build/release's compile database and asks the pixi
# clang++ for its include paths (--query-driver; its .cfg adds the conda include dirs, which a
# standalone clangd would otherwise miss). Extra arguments are passed on to clangd.
# Usage: scripts/fc-clangd.sh [clangd args]          e.g. as an editor's or Serena's clangd path
#        scripts/fc-clangd.sh --check=src/App/Document.cpp   (run in ~/src/FreeCAD)
FREECAD="${FREECAD:-$(uv run --project "$(dirname "$0")/.." --quiet cg-project freecad root)}"
exec clangd-21 \
  --compile-commands-dir="$FREECAD/build/release" \
  --query-driver="$FREECAD/.pixi/envs/default/bin/clang++" \
  "$@"
