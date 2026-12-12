---
name: query-codegraph
description: Answer questions about an indexed codebase (FreeCAD, OpenSCAD, NodeGraphQt, LinuxCNC) from codegraph's Neo4j graph - callers, call sites, overrides, class members, includes, impact of a change, type hierarchy, FreeCAD object/view-provider types. Use before writing any Cypher against the graph, and when a graph query returns nothing unexpectedly.
---

# Query the codegraph graph

## Before the first query
1. Read `docs/schema-guide.md` (the names that exist, every relationship's direction, the
   pitfalls). Do not guess property names: an unknown property returns no rows, not an error.
2. Look for a starter query in `queries/starter/` that answers the question or comes close
   (titles are their first line); adapt it rather than writing from scratch.
3. Know which project is meant (`freecad`, `openscad`, `nodegraphqt`, `linuxcnc`, `graphkit-core`); ask if it is unclear.

## Writing the query
- Anchor on one node with `{project: '<name>', ...}` and a key the guide lists (`qname`, `usr`,
  `path`, `id`, `type_name`); go from there over relationships.
- Check each relationship's direction in the guide (`CALLS` caller -> callee; `OVERRIDES` and
  `INHERITS` derived -> base).
- Match callees and bases as `:Function` / `:Class` when the question is about the project's own
  code: most call targets are `:External` stubs without `qname`.
- Always bound the result (`LIMIT`, a module prefix on `file`/`path`).

## Running it
- In a Claude Code session in this repository: the read-only MCP server `codegraph-neo4j`
  (`read-cypher`, `get-schema`).
- From a shell: `uv run python` with `codegraph_store.settings` for the connection, read-only
  session; or add the query under `queries/` and run `uv run cg-check-queries`.

## When the result looks wrong
- **No rows:** check names against the guide or `get-schema`, then the direction, then the project
  filter, before concluding that something does not exist. Say which check found the problem.
- **Too many rows:** overloads share a `qname` (use `usr`), or the anchor lacks a project filter.
- **Suspicious counts:** compare with the loaded revision (`MATCH (r:Run {project: ...}) RETURN r.rev`).
- If the graph cannot answer the question (a fact it does not record), say so and add an entry to
  `docs/graph-gaps.md` (asked, graph answer, missing fact, would be fixed by), and a question with
  its right answer to `questions/` (`questions/README.md`), so the fix can be seen to work.

## Reporting
Give the answer with the query that produced it, the project and revision it reflects, and any
limit that applies (e.g. macro-declared methods, `locs` pointing at macro lines).
