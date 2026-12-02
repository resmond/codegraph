# Exploring the graph and using it for supervised refactoring

Status and plan, 2026-11-27. The graph model itself is documented in
`packages/store/src/codegraph_store/model.py`; counts of the first runs are in `docs/build-log-2026-11.md`.

Goal: use the graph to plan, apply, check and record small, reviewed refactoring and enhancement
edits to FreeCAD, one at a time, with the human deciding at each step.

## 1. Schema 0.2 at a glance

- Nodes: `Module` (workbench/area), `File` (with git churn), `Symbol` + kind label
  (`Function`, `Class`, `Field`, `Variable`, `Type`, `Enum`, `Namespace`; key: libclang USR),
  `Symbol:External` (Qt, OpenCASCADE, std, Boost targets), `PyModule`/`PyClass`/`PyFunc`,
  `PyExternal`, `Run`.
- Relationships: `CALLS {n, sites}`, `OVERRIDES`, `USES_TYPE`, `INHERITS {access}`, `CONTAINS`, `DECLARED_IN`,
  `INCLUDES`, `CO_CHANGED {n}`, `IMPORTS {how, names}`.
- Test code: `File.test`, `Symbol.test` (C++ under `tests/`).
- Draw it: `CALL db.schema.visualization()` in the Browser (query 01).

## 2. Tools for exploring

| Tool | Use | Status |
|---|---|---|
| Neo4j Browser (port 7474) | Ad-hoc Cypher, expanding nodes; starter queries in `queries/starter/` | In use |
| Official Neo4j MCP server (github.com/neo4j/mcp, GPL-3.0), read-only | Claude queries the graph during sessions (impact, callers, hierarchy) | Working: `.mcp.json` + `scripts/neo4j-mcp.sh` (APOC deployed 2026-11-27) |
| Sourcetrail community fork (github.com/petermost/Sourcetrail, GPL-3.0) | Interactive C++ navigation of FreeCAD from `compile_commands.json`, next to the source | Not installed: binaries sponsor-only since 2026.10; source build needs LLVM 22, Qt6, Boost |
| NeoDash Labs (Apache-2.0, best-effort maintenance) | Saved dashboards: hotspots, coupling, test reach | 2.4.11 next to Neo4j, port 5005 (2026-11-29); exports in `dashboards/` |
| Bloom / Explore | Point-and-click exploration | Skipped: not free on Community Edition locally |
| qt-graphkit (github.com/resmond/qt-graphkit) | The long-term custom UI | Phase 1b |

## 3. Open-source assets to borrow from

- Code-graph vocabularies: **Kythe** (node/edge kinds), **SCIP** (Sourcegraph symbol format).
  Align our names with one of them before the schema grows.
- Deeper graphs: **Joern** code property graph and **Fraunhofer AISEC `cpg`** (control and data
  flow); Joern has an LLM MCP server (codebadger, 2026). Reference only for now.
- Edit tools: **Serena** (MCP, symbol-level edits through clangd), **clang-tidy** fix-its and
  custom checks, **clangd** rename, **clang-include-cleaner / IWYU**, **ast-grep** (C++ and
  Python structural rewrites), **LibCST** (Python codemods). Installed 2026-11-29: ast-grep 0.51.3,
  LibCST 1.9.0, Serena 2.1.0 (registered for sessions in `~/src/FreeCAD`); clangd, clang-tidy and clang-include-cleaner
  21.1.8, run via `scripts/fc-clangd.sh` / `scripts/fc-clang-tool.sh`. IWYU not installed. Details: tool-tasks.md §1.

## 4. The supervised edit loop (target)

1. Plan: query the impact set of the intended change (callers, overrides, includes, tests).
2. Record the intent as an annotation (decision §2), keyed by USR / qualified name.
3. Apply with a structural tool (clang-tidy / clangd / ast-grep / LibCST), never by text editing.
4. Build and run the affected tests.
5. Re-parse only the affected TUs; diff the graph before vs after against the stated intent.
6. Human review of the diff + graph delta; record the outcome on the annotation; commit.

## 5. To-do

Exploring (now):
- [x] Starter query pack, `queries/starter/` (16 queries; Browser favourites); checked by
      `uv run cg-check-queries` (2026-11-27: 16/16 return rows)
- [x] Official Neo4j MCP server v2.1.2, read-only, telemetry off: `scripts/neo4j-mcp.sh`,
      `.mcp.json` (project server `codegraph-neo4j`)
- [x] Enable APOC Core on the server (deployed 2026-11-27): `--check` gives
      `neo4j-mcp 2.1.2`, tools `get-schema`, `read-cypher` (no write tool). A logged
      `gds.version` error is the optional GDS probe: harmless.
- [ ] Approve the `codegraph-neo4j` MCP server in a Claude Code session started in ~/projects/codegraph
- [ ] Try the Sourcetrail fork on FreeCAD's `compile_commands.json`
- [ ] Try NeoDash Labs with a hotspot / coupling / test-reach dashboard (read-only DB user;
      Community Edition has no roles, so keep it on the development machine only)

Schema for editing (next, in order of value):
- [x] Call sites with positions: `CALLS.sites` ("file:line:col", max 200 per edge); schema 0.2,
      run 2026-11-27: 434,072 edges, 718,468 sites (queries 18, 19)
- [x] `OVERRIDES` edges via libclang's clang_getOverriddenCursors (ctypes): 24,816 (16,281 to
      FreeCAD methods, 8,535 to Qt/OCC/std); queries 17, 19, 20
- [ ] Python-to-C++ binding links: `*Py.xml` -> generated `*PyImp.cpp` wrappers -> C++ methods
- [ ] Macro usage (PROPERTY_HEADER, TYPESYSTEM_*, ...): expansion sites as edges
- [ ] Keep runs side by side instead of wiping (run id on facts), and a graph diff between runs
- [ ] Incremental re-parse of the TUs affected by an edit (from compile_commands + INCLUDES)
- [ ] Align node/edge names with Kythe or SCIP (decide which)
- [x] `packages/annotations`: annotation files (`annotations/proposals/*.yaml`), overlay load
      (`cg-annotations load`, `cg-load --annotations`), orphans flagged; record of refactor
      intents and review outcomes (2026-11-30)
- [ ] Transitive test reach (test -> function within N hops), and link FreeCAD's Python tests
- [ ] Directed analysis by a local LLM over the graph (`packages/llm-jobs`: GraphRAG context
      packs -> reviewed findings):
      `docs/plans/2026-12-01-graphrag-analysis.md` (proposed 2026-12-01)

Editing (after the schema items above):
- [ ] Pick the edit toolchain per kind of change (Serena vs clang-tidy vs ast-grep vs LibCST)
- [ ] First supervised refactor end to end, small and low risk (e.g. an include cleanup in one
      module, checked by include fan-in and a rebuild)
      Pilot 2026-11-30 (`cg-propose missing-override`, Mod/Surface): 0 genuine proposals - the
      module is clean apart from macro-declared methods. Reviewing the first output found two
      false-positive classes, now rules with tests (macro-declared commands proposed at their
      out-of-class definition; `template<>` specialisations). Whole tree: 337 candidates, 223 of
      them in Robot's vendored KDL / utilities. `DEF_STD_CMD_A` alone declares 2,076 overriding
      methods without `override`: one change in src/Gui/Command.h.
      Trial 2026-12-01 (Mod/Material, the full loop): 11 proposals accepted and applied on a
      worktree; the build failed - marking one member makes clang require `override` on every
      overriding member of the class, including those a macro declares. Proposals are now judged
      per class (a1627f5); details in refactor-pilot-surface.md.
