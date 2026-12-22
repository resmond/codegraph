# codegraph

Turns source trees into a queryable graph in Neo4j, for exploring a large codebase and for
planning small, reviewed refactorings. Indexed so far: [FreeCAD](https://github.com/FreeCAD/FreeCAD)
(C++ and Python), [OpenSCAD](https://github.com/openscad/openscad) (C++) and
[NodeGraphQt](https://github.com/jchanvfx/NodeGraphQt) (Python), side by side in one database.

What the graph holds: symbols keyed by stable USRs, calls with call-site positions, overrides,
inheritance, type use, includes, per-function lines and complexity; Python modules, classes,
functions and imports; per-file git churn, authors and co-change. For FreeCAD it also lifts the
application's own type system (document-object, extension, view-provider and property types,
workbenches) from the facts and the source.

## Pieces
| Part | Does |
|---|---|
| `cg-extract-cpp`, `cg-extract-py`, `cg-extract-git` | Parse a project into JSON Lines fact records (libclang 21 via the build's `compile_commands.json`; Python `ast`; git history). Parallel and resumable |
| `cg-load` | Loads one project's facts into Neo4j, replacing only that project's nodes |
| `cg-lift-types`, `cg-scan-types` | FreeCAD's type system on top of the facts |
| `cg-lift-boundaries` | Where code crosses languages or programs: `:Boundary`, `:Endpoint` and the declarations, implementations and uses on each side (`docs/boundaries.md`) |
| `cg-structure` | Which files a module rests on and which belong together: users, size and cluster on each source file, `:Cluster` (`docs/plans/2026-12-11-structure-layer.md`) |
| `cg-history`, `cg-when` | Since when a fact holds and what went: each run compared with the one before, kept in a file per project beside the graph (`docs/plans/2026-12-12-revision-time.md`) |
| `cg-propose`, `cg-annotations` | Draft refactor proposals from graph evidence; human review lives in `annotations/` (files in git, overlaid on the graph) |
| `queries/`, `cg-check-queries` | Starter Cypher for exploring, kept working by a check |
| `questions/`, `cg-check-answers` | Real questions with known answers, scored against the graph after each load |
| `scripts/nightly.sh` | Sync, build, extract and load every project unattended, then your own post-run hooks |
| `scripts/neo4j-mcp.sh` | Read-only Neo4j MCP server so an AI assistant can query the graph |

The graph UI is a separate project: [qt-graphkit](https://github.com/resmond/qt-graphkit).

## Quick start
```bash
uv sync --all-packages
# a stream: ~/.config/codegraph/streams/<stream>.toml (docs/streams.md), then
export CODEGRAPH_STREAM=<stream>
uv run cg-stream show                      # its profiles, folders, graph and the graph's stamp
uv run cg-project list                     # its projects
uv run cg-config                           # its connection (never the password)
uv run cg-extract-cpp --project freecad --out "$(uv run cg-stream path runs)/test" --limit 20
uv run cg-load --run "$(uv run cg-stream path runs)/test" --dry-run
```

Before a full run, build the project for analytics as described in
[docs/projects.md](docs/projects.md) (the compiler must match libclang 21).

## Documentation
- [docs/schema-guide.md](docs/schema-guide.md) - read before writing Cypher: names, directions, pitfalls
- [docs/decisions.md](docs/decisions.md) - structure, dependencies and why (plan of record)
- [docs/projects.md](docs/projects.md) - checkouts, builds, what is parsed
- [docs/extraction-tools.md](docs/extraction-tools.md) - the extractors: what each reads and records, blind spots, formats and standards
- [docs/boundaries.md](docs/boundaries.md) - where code crosses between languages, programs and projects (catalogue; not in the graph yet)
- [docs/running-the-pipeline.md](docs/running-the-pipeline.md) - what a machine needs, one writer at a time
- [docs/streams.md](docs/streams.md) - streams: one programme's profiles, folders and graph, named on every command
- [docs/explore-and-refactor.md](docs/explore-and-refactor.md), [docs/tool-tasks.md](docs/tool-tasks.md) - using the graph
- [docs/code-paths.md](docs/code-paths.md) - code-paths: the chop over calls and over basic blocks, what each answers (levels 1-4)
- [docs/porting-large-codebases.md](docs/porting-large-codebases.md) - background: porting a large codebase to another language with Claude, and where the graph helps
- [docs/freecad-type-system.md](docs/freecad-type-system.md) - FreeCAD's types in the graph
- [docs/dossier-template.md](docs/dossier-template.md) - making the case for an upstream PR
- Schemas (LinkML, checked against the code): `packages/schema/linkml/`, `packages/freecad-types/linkml/`
- History: [docs/build-log-2026-11.md](docs/build-log-2026-11.md), [docs/refactor-pilot-surface.md](docs/refactor-pilot-surface.md)

License: LGPL-2.1-or-later. See [LICENSE](LICENSE).
