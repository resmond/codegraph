# codegraph

codegraph turns source trees - FreeCAD, plus OpenSCAD and NodeGraphQt (schema 0.4, one project
per profile in `packages/schema/src/codegraph_schema/projects/`) - into a queryable graph in Neo4j. Extractors parse
FreeCAD's C++ with libclang (via the build's `compile_commands.json`), its Python with `ast`,
and its git history, writing regenerable JSONL fact records; a loader puts them into Neo4j on
amd-speech, and human annotations (kept as files in git) are overlaid on top. The graph UI is
a separate project, qt-graphkit (github.com/resmond/qt-graphkit). Status: `docs/status.md`.

Design decisions and their reasons are in [docs/decisions.md](docs/decisions.md).
Read it before changing structure, dependencies or deployment.

## Machines
| Machine | Role | How |
|---|---|---|
| NUC (this machine) | Runs the agent session; holds this repo, the FreeCAD build tree, `compile_commands.json`, IntelliJ and the UI | Claude Code in VS Code or tmux, Remote Control on |
| AMD server (`ssh amd-speech`, 192.168.1.16) | No agent. Runs Neo4j (Docker); also hosts latency-sensitive speech services | Changed only via the deployment repo, applied over SSH from the NUC |

## Rules for Claude
1. Server changes go through the deployment repo, `~/configs/homelab` (its own CLAUDE.md
   rules apply there): edit, commit, then apply over SSH with its `scripts/`
   (`docker compose up`, checks, logs; compose dir `/opt/speech` on the server).
   Never edit files live on the server.
2. Never run two independent agents on one working tree; use
   `claude remote-control --spawn worktree` for parallel sessions.
3. The AMD server shares its GPU/CPU with speech services: check load before heavy jobs there.
4. Parsed facts are regenerable; human annotations are not. Never overwrite or delete
   annotations when re-indexing. Facts: `~/.cache/codegraph/runs/<run>/` (never committed).
   Annotations: `annotations/` in this repo, keyed by USR / Python qualified name (§2).
5. Commit with a clear message after each working change.

## Layout (uv workspace, decisions.md §1)
| Package | Does | Deps |
|---|---|---|
| `packages/schema` | record types, `JsonlWriter`, schema version; project profiles + `cg-project` | none |
| `packages/extract-cpp` | `cg-extract-cpp`: libclang -> `tus/*.jsonl`, parallel + resumable | schema |
| `packages/extract-py` | `cg-extract-py`: Python ast -> `python.jsonl` | schema |
| `packages/extract-git` | `cg-extract-git`: churn, authors, co-change -> `git.jsonl` | schema |
| `packages/store` | `cg-load`: run -> Neo4j (replaces that project's facts - every fact node has `project` and `uid` = `<project>:<key>`; keeps other projects, `:Annotation`, NeoDash dashboards and cadcam-kg's `:KgDoc` nodes); graph model in `store/model.py` | schema, neo4j |
| `scripts/nightly.sh` + `systemd/` | Night run at 23:30 (user timer): per project sync (follow branch / pin tag, clean only), build, extract, load (FreeCAD: + lift + scan + annotations); then cadcam-kg docs, queued tasks (`nightly.sh queue "<cmd>"`), FreeCAD baselines; summary in `~/.cache/codegraph/nightly-latest/` | - |
| `packages/annotations` | `cg-annotations load / report`: annotation files in `annotations/` (refactor proposals) overlaid on the facts as `:Annotation:RefactorProposal` -[:PROPOSAL_TARGETS]-> `:Symbol`; orphans flagged; `cg-load --annotations` | schema, store, pyyaml |
| `packages/proposer` | `cg-propose missing-override --module Mod/X`: writes proposal files from graph evidence + source text; never edits FreeCAD, never overwrites reviewed proposals | annotations, store, freecad-types |
| `packages/freecad-types` | `cg-lift-types`: FreeCAD object / extension / view-provider / property types from the loaded facts (after every load); `cg-scan-types`: view providers, property group/doc, `*Python` bases, Python feature types and workbenches from FreeCAD source text (checkout must match the run). `cg-load --lift-types --scan-types` does all three via the `codegraph.post_load` entry points; rules in `lift.py`, `scan*.py` | schema, store, neo4j |
Extractors never import `store`. Long C++ runs: `scripts/overnight-parse.sh`.
Project checkouts, build recipes and what is parsed: `docs/projects.md`; running the pipeline
elsewhere (needs, one writer at a time, planned `pipeline` entry point): `docs/running-the-pipeline.md`.
Querying: starter Cypher in `queries/` (`uv run cg-check-queries`; each starts with
`WITH 'freecad' AS project` - queries must filter their anchor node by `project`); MCP server `codegraph-neo4j`
(`.mcp.json` -> `scripts/neo4j-mcp.sh`, read-only) lets Claude query the graph. Plan for
supervised refactoring: `docs/explore-and-refactor.md`.

## Tool versions
- libclang 21.1.8 from Ubuntu (`/usr/lib/llvm-21/lib/libclang-21.so.1`, the pixi `clang++`'s
  exact version; not the pixi `libclang.so.13`, which is clang 23), Python bindings
  `clang==21.1.7`; include setup in `extract-cpp/toolchain.py`
- Neo4j Python driver `neo4j` 6.4 (`store`); password read over SSH from the server's `.env`
- Python via uv (own env, not FreeCAD's pixi env)
- Neo4j `neo4j:5.26.34-community` on `amd-speech` (heap 8G, page cache 16G, 6 CPUs, 28g)
- Index input: `~/src/FreeCAD/build/release/compile_commands.json`

Details and reasons: decisions.md §3–5.
