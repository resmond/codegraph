# Build log: first runs, 2026-11-26 to 2026-11-27

Kept as a dated record of how the first FreeCAD index was built and what it found (it was the
status page until 2026-12-01). Current state: CLAUDE.md, the night run's summary and `cg-load`'s
verify output. Machine-specific details were removed when codegraph stopped describing its
deployment.

## Done
- Neo4j `neo4j:5.26.34-community` running in Docker on a separate server (heap 8g, page cache
  16g, 6 CPUs, 28g; Bolt and Browser reachable from the indexing machine only), deployed from a
  deployment repository. Password: the server's `.env` only.
- Decisions §3–§6 approved (`docs/decisions.md`): libclang 21, uv Python, Neo4j sizing, machine roles.
- UI moved out of codegraph: the graph UI is qt-graphkit (github.com/resmond/qt-graphkit), so
  codegraph is backend only (schema, indexer, annotation store).

## Open decisions (both decided later that day: option B, see decisions.md)
- §1 package layout: option B recommended (uv workspace, one package per stage), minus `apps/ui`.
- §2 facts vs annotations: option B recommended (annotations as files in git, overlay in Neo4j).

## Parser facts (probe 2026-11-26)
- Library: Ubuntu `libclang-21.so.1` (21.1.8 = the compiler's version), Python bindings
  `clang==21.1.7`, headers from the pixi resource dir `~/src/FreeCAD/.pixi/envs/default/lib/clang/21`.
  Correction: the pixi `libclang.so.13` is clang 23.1.4, not 21; it caused the
  `__builtin_ia32_*` errors and truncated TUs at clang's 20-error limit (now `-ferror-limit=0`).
- libclang ignores the conda compiler's `.cfg` include setup: pass `-nostdinc -nostdinc++`, then
  `-isystem` for each path `clang++ -E -x c++ - -v` lists (pixi include, conda GCC 13 libstdc++,
  clang builtins, conda sysroot). Without this, Boost headers are not found.
- Input: `~/src/FreeCAD/build/release/compile_commands.json`, 3,692 TUs, 22 workbenches, FreeCAD at
  weekly-2026.11.26 (`226841e6cd`).
- Probe: Document.cpp 12.8 s / 0 errors, TopoShape.cpp 9.9 s / 0, ViewProviderSketch.cpp 19.5 s /
  4 errors (`__builtin_ia32_sqrtss`, x86 intrinsics); peak 1.2 GB per process.

## Overnight extraction (built 2026-11-26)
- Workspace per decision §1 option B: `packages/schema`, `extract-cpp`, `extract-py`, `extract-git`.
- C++: 3,692 compile entries; 1,525 skipped as not FreeCAD code (src/3rdParty, qrc_*, moc_*),
  about 2,167 parsed. Test on the 24 largest: 7-51 s each, 1.7 min on 6 workers, 0 failures.
  First full run (18:54) used the clang-23 library by mistake: 25% of TUs had SIMD errors and 8+
  were truncated. Stopped at 1,638/2,167 and kept as `<run>-clang23-partial`; restarted 19:47
  with libclang 21.1.8: 0 errors in the first 52 TUs (Area.cpp: 15,649 records vs 2,665).
- Output: `~/.cache/codegraph/runs/<date>-freecad-<rev>/` with `tus/*.jsonl` (one per TU),
  `python.jsonl`, `git.jsonl`, `progress.log`, `failures.jsonl`, `runs.jsonl`.
- Launch: `scripts/overnight-parse.sh` (systemd user unit `codegraph-parse`, blocks sleep).
- Known gaps: no `overrides` edges yet (bindings lack overridden-cursor access); per-worker
  header dedup means some header facts repeat — the loader dedupes by (usr, file, line, def).

## Morning list (2026-11-27)
- [x] Check the overnight run finished: `tail -3 <run>/progress.log`, `failures.jsonl` empty,
      errors per TU (expect 0). Delete `<run>-clang23-partial` when no longer needed.
- [x] `packages/store`: Neo4j loader for the run — constraints/indexes, dedupe symbols by
      (usr, file, line, def), stub nodes for external call/type targets, load python.jsonl and
      git.jsonl, link files to churn and modules.
- [x] Test code: the 193 TUs under `tests/` were parsed but mostly skipped, because
      `is_project_file` only counts `src/` and `build/`. Count `tests/` as project code (flagged
      as test), re-parse just those (`--match /tests/`, ~10 min), and load "test calls code"
      edges.

## Overnight run result and first load (2026-11-26, 21:55-22:30)
- Run `2026-11-26-freecad-226841e6cd`: 2,167 TUs in 1.04 h, 0 failed; 1 TU with a diagnostic
  (`src/Base/PyTools.c`: "argument unused: -nostdinc++", harmless; C TUs should drop that flag).
  3.23 M records, 794 MB. The clang-23 partial and test runs were deleted.
- `uv run cg-load --run <run>` (`--dry-run` first): builds the graph in 30 s / 1.1 GB, loads in
  48 s. Loaded: 113,491 symbols (+43,675 external stubs), 14,525 files, 141 modules,
  28,443 Python nodes; 394,496 CALLS, 222,869 USES_TYPE, 4,543 INHERITS, 32,160 INCLUDES,
  28,569 CO_CHANGED, 10,635 IMPORTS. Database counts match the model.
- Sanity: 311 classes derive from App::DocumentObject; Sketcher->Part is the largest
  cross-workbench call flow (1,330 edges).
- Known gaps: File nodes include git-only paths (deleted files, docs) - no `exists` flag yet;
  Python `bases` are a property, not INHERITS edges; no `overrides` edges; `test` is a path
  heuristic (`tests/`, `/Test`). Test TUs are still the next item below.

## Test code (2026-11-26, 22:05)
- `is_project_file` now counts `tests/` (GoogleTest comes from the pixi env, so stays external).
  The 193 test TUs were re-parsed into the same run (`--match /tests/`, 5 min, 0 failed, 0
  errors); the old outputs are in `<run>/superseded/tests-pre-fix/` (not loaded).
- Symbols under `tests/` carry `test: true`. Reload: 135,203 symbols (21,715 test), 434,085 CALLS.
- Tests call 1,672 distinct FreeCAD functions directly (7,752 edges). Direct share of defined
  functions per module: Base 15%, App 7%, Points 7%, Material 5%, Part 2.5%, Gui 1%,
  Sketcher 1%, TechDraw 0.1%.
- Limits: only direct calls (no transitive reach yet), and only the C++ GoogleTest suite;
  FreeCAD's Python tests (`Test*.py` in src/Mod, run by FreeCAD itself) aren't linked to C++.

## Exploring and supervised refactoring (2026-11-27)
Plan and to-do list: `docs/explore-and-refactor.md`. Done: starter queries (`queries/`, checked
by `cg-check-queries`), official Neo4j MCP server (read-only) via `.mcp.json`. APOC deployed; the
MCP server answers with `get-schema` and `read-cypher`.

## Schema 0.2 run (2026-11-27)
- Run `2026-11-27-freecad-226841e6cd` (same FreeCAD rev): 2,167 TUs in 1.14 h, 0 failed, 925 MB;
  python.jsonl/git.jsonl copied from the 2026-11-26 run. Loaded in 1.2 min: 135,200 symbols
  (+45,955 external), 434,072 CALLS with 718,468 call sites, 24,816 OVERRIDES.
- Most-overridden: Gui::Command::activated (694), isActive (661), Base::BaseClass::getPyObject (111).
- `cg-check-queries`: 20/20. The 2026-11-26 run can be deleted.
