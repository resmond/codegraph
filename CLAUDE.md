# codegraph

codegraph turns source trees - FreeCAD, plus OpenSCAD, NodeGraphQt and LinuxCNC (schema 0.4, one project
per profile in `packages/schema/src/codegraph_schema/projects/`) - into a queryable graph in Neo4j. Extractors parse
FreeCAD's C++ with libclang (via the build's `compile_commands.json`), its Python with `ast`,
and its git history, writing regenerable JSONL fact records; a loader puts them into Neo4j,
and human annotations (kept as files in git) are overlaid on top. The graph UI is a separate
project, qt-graphkit (github.com/resmond/qt-graphkit). What is loaded: the night run's summary
(`nightly-latest/summary.txt` in the stream's work folder) and `cg-load`'s verify output; the first runs
are recorded in `docs/build-log-2026-11.md`.

Design decisions and their reasons are in [docs/decisions.md](docs/decisions.md).
Read it before changing structure, dependencies or deployment.
`scratch-notes/` is vestigial: git-ignored, local only, legacy notes kept until they are deleted;
read them for ideas only, never plan from them or cite them in committed files.

## Where things run
The indexer runs next to the source and build trees; Neo4j can be anywhere reachable. The
connection comes from `codegraph_store.settings` (`$NEO4J_URI`, else the stream's file;
`uv run cg-config` shows it). Every command works for one **stream** (`--stream` or
`$CODEGRAPH_STREAM`, refused without one): its profiles, state folders and graph come from
`~/.config/codegraph/streams/<stream>.toml`, and a writer refuses a database not stamped for it
(`docs/streams.md`; `uv run cg-stream show`). Nothing about a particular machine belongs in this repository:
keep that in your own `CLAUDE.local.md` (not committed) and your deployment notes.

## Rules for Claude
1. Never run two independent agents on one working tree; use
   `claude remote-control --spawn worktree` for parallel sessions.
2. Parsed facts are regenerable; human annotations are not. Never overwrite or delete
   annotations when re-indexing. Facts: the stream's runs folder (`cg-stream path runs`; never committed).
   Annotations: `annotations/` in this repo, keyed by USR / Python qualified name (§2).
3. No host names, addresses or personal paths in committed files: configuration and
   `CLAUDE.local.md` hold them.
4. Commit with a clear message after each working change.

## Layout (uv workspace, decisions.md §1)
| Package | Does | Deps |
|---|---|---|
| `packages/schema` | record types, `JsonlWriter`, schema version; project profiles + `cg-project` | none |
| `packages/extract-cpp` | `cg-extract-cpp`: libclang -> `tus/*.jsonl`, parallel + resumable | schema |
| `packages/extract-py` | `cg-extract-py`: Python ast -> `python.jsonl` | schema |
| `packages/extract-git` | `cg-extract-git`: churn, authors, co-change -> `git.jsonl` | schema |
| `packages/store` | `cg-load`: run -> Neo4j (replaces that project's facts - every fact node has `project` and `uid` = `<project>:<key>`; deletes only nodes of its own project, never annotations, and nothing without a project); graph model in `store/model.py` | schema, neo4j |
| `scripts/nightly.sh` + `systemd/` | Night run at 23:30 (user timer `codegraph-nightly@<stream>`, one stream per run): per project sync (follow branch / pin tag, clean only), build, extract, load (FreeCAD: + lift + scan), boundary lift, annotations overlaid after the last load; then your post-run hooks (`~/.config/codegraph/nightly.d/*.sh`), queued tasks (`nightly.sh queue "<cmd>"`), FreeCAD baselines; summary in `~/.cache/codegraph/nightly-latest/` | - |
| `scripts/pipeline.sh` | One entry point for full and partial runs (`status`, `setup`, `sync`, `refresh full`, `refresh <project> --stage ...`, `check`, `try`, `publish`, `dates`, `--on HOST`, `--dry-run`, `--bg`), wrapping nightly.sh via `NIGHTLY_STEPS`; per-machine settings in `~/.config/codegraph/pipeline.env`; `docs/running-the-pipeline.md` | - |
| `packages/annotations` | `cg-annotations load / report`: annotation files in `annotations/` (refactor proposals) overlaid on the facts as `:Annotation:RefactorProposal` -[:PROPOSAL_TARGETS]-> `:Symbol`; orphans flagged; `cg-load --annotations` | schema, store, pyyaml |
| `packages/proposer` | `cg-propose missing-override --module Mod/X`: writes proposal files from graph evidence + source text; never edits FreeCAD, never overwrites reviewed proposals | annotations, store, freecad-types |
| `packages/freecad-types` | `cg-lift-types`: FreeCAD object / extension / view-provider / property types from the loaded facts (after every load); `cg-scan-types`: view providers, property group/doc, `*Python` bases, Python feature types and workbenches from FreeCAD source text (checkout must match the run). `cg-load --lift-types --scan-types` does all three via the `codegraph.post_load` entry points; rules in `lift.py`, `scan*.py` | schema, store, neo4j |
| `packages/boundaries` | `cg-lift-boundaries`: boundaries between languages / programs (`docs/boundaries.md`) from the loaded runs' `init` / `callarg` / `ret` / `pycall` records and source text at each run's revision (FreeCAD Python/C++, FreeCAD/OpenSCAD CSG, LinuxCNC Python/C); replaces every `:Boundary` / `:Endpoint` and their links; night run step after the loads; rules in `rules.py`, boundaries in `boundaries.toml` | schema, store, neo4j |
| `packages/structure` | `cg-structure`: from the loaded links between files, how many files use each one (`File.users`), its size and its `:Cluster` with a stability; replaces the project's previous values in one transaction; night run step after FreeCAD's load; rules in `rules.py` | store, neo4j, networkx |
| `packages/pipeline` | `cg-pipeline`, behind `pipeline.sh`: `--on HOST` (run on another machine, follow it; a `try` sends this checkout's code as it is), the guard that a try never loads into the main database, pruning, dates after a load elsewhere; rules in `rules.py` | store, history, neo4j |
| `packages/history` | Revision time: `cg-history add RUN` compares a run with the one before and keeps what came and went, with the commits that can have done it, in the stream's history folder, `<project>.sqlite` (**not a cache: cannot be made again once the run folders are gone**); `cg-history stamp` writes `since` on live facts after a load; `cg-when NAME [OTHER]`, `--between REV REV`. Runs are comparable only when made by the same extractor code (`rules` in the run record, `codegraph_schema/rules.py`) | schema, store, extract-cpp, extract-py, neo4j |
| `packages/scan-sources` + `scan-sources/` | `cg-scan-sources render / check / refresh-libclang / load`: records of the outside tools the extractors parse with (libclang first), at two levels: tool level (every option offered, ours, what is left unset; every output element, its documented meaning, what we consume) and stream level (`streams/<stream>.yaml`: a programme's projects, its page rendered from their profiles). `.md` generated; tests check the records against the code and the profiles. Lineage (`lineage.py`, `scan-sources/lineage.md`): where each kind of fact comes from, generated from the records and the fact schema; `load` writes it to the graph (`:ParseTool`, `:ToolElement`, `:ToolOption`, `:FactKind`, `:BuildOption`, linked to each `:Run`), night run step after the loads | pyyaml, store, neo4j |
Extractors never import `store`. Long C++ runs: `scripts/overnight-parse.sh`.
Schemas (LinkML, checked against the code by tests): facts `packages/schema/linkml/code_analysis.yaml`,
FreeCAD types `packages/freecad-types/linkml/freecad_types.yaml` (narrative: `docs/freecad-type-system.md`;
first proposer pilot: `docs/refactor-pilot-surface.md`). When the graph model changes, change the schema
in the same commit.
Upstream pull requests from reviewed proposals: one dossier each, from `docs/dossier-template.md`
(only accepted proposals whose branch was built and tested).
Project checkouts, build recipes and what is parsed: `docs/projects.md`; running the pipeline
elsewhere (needs, one writer at a time, `try` and `publish`): `docs/running-the-pipeline.md`.
Before writing Cypher read `docs/schema-guide.md` (names, directions, pitfalls; skill `query-codegraph`).
Tests for a function or a diff, both languages: `uv run cg-tests-for <name> | --diff A..B`
(`store/tests_for.py`; ranked by how specific the path is, prints the commands to run).
Who writes a field on a code-path from one call to another: `uv run cg-writers-between A B --field F`
(`store/between.py`; levels in `docs/code-paths.md`).
What recomputing a FreeCAD object changes besides its result: `experiments/execute-audit/`
(static audit of every `execute()`, checked against FreeCAD's own tests).
Is the graph right? `questions/*.toml`: real questions whose answers were found without the graph;
`uv run cg-check-answers` scores them (night run step `answers`). When a gap is fixed or a new kind
of fact is added, add or tighten a question in the same commit (`questions/README.md`).
Questions that take several queries, as data for a program to run: `questions/in-steps/` (form in the same README;
checked by `cg-check-queries`).
Querying: starter Cypher in `queries/` (`uv run cg-check-queries`; each starts with
`WITH 'freecad' AS project` - queries must filter their anchor node by `project`); MCP server `codegraph-neo4j`
(`.mcp.json` -> `scripts/neo4j-mcp.sh`, read-only) lets Claude query the graph. Plan for
supervised refactoring: `docs/explore-and-refactor.md`.

## Tool versions
- libclang 21.1.8 from Ubuntu (`/usr/lib/llvm-21/lib/libclang-21.so.1`, the pixi `clang++`'s
  exact version; not the pixi `libclang.so.13`, which is clang 23), Python bindings
  `clang==21.1.7`; include setup in `extract-cpp/toolchain.py`
- Neo4j Python driver `neo4j` 6.4 (`store`); credentials from `$NEO4J_PASSWORD` or an auth command (`store/settings.py`)
- Python via uv (own env, not FreeCAD's pixi env)
- Neo4j `neo4j:5.26.34-community` (5.26 LTS; sizing used so far: heap 8G, page cache 16G, decisions §5)
- Index input: `~/src/FreeCAD/build/release/compile_commands.json`

Details and reasons: decisions.md §3–5.

## Commands the user would run
Don't give the user a command to copy and paste. Ask with the question dialog (AskUserQuestion): say
in plain words what it does, show the exact command, and offer Yes and No (the dialog adds Other). On
Yes, run exactly that with the Bash tool, its output also in `~/claude-logs/<name>.log`; one command
per question. Only what needs the user's own terminal (a sudo password, an interactive login) is
given as text. A refused or blocked command is not tried again another way.
