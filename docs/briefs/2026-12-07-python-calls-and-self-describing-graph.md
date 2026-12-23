---
id: brief-2026-12-07-python-calls-and-self-describing-graph
kind: brief
track: T2
status: journaled
read_first:
  - docs/graph-gaps.md
  - docs/schema-guide.md
  - docs/tool-tasks.md
  - packages/extract-py/src/codegraph_extract_py/__init__.py
  - packages/schema/linkml/code_analysis.yaml
---
# Brief: Python call edges, and a graph that describes itself

**Journaled in the sift (2026-12-22, agreed by the owner):** kept as the ideas-journal entry "A codegraph MCP that says "not recorded"" (cadcam-kg `program/journal/ideas.md`, pipeline-and-graph; sift #17). Not active work: a brief comes from the entry when the owner decides to act on it.

**Taken up 2026-12-23:** Part C, items 2 to 4, in brief-2026-12-23-question-tools-over-mcp.

**Acting repository:** codegraph. **Origin:** a FreeCAD session (OpenSCAD importer, issue
#31390) asked the graph who calls `importCSG.checkObjShape` and got nothing; the answer came from
`grep`. Five gaps are logged in `docs/graph-gaps.md` under 2026-12-07.

## Checked 2026-12-07
- `:PyFunc` has only `CONTAINS` edges in both directions, in both Python projects (`freecad`
  23,687 functions, `nodegraphqt` 1,003). `CALLS` exists only between C++ symbols.
- `extract-py` writes `pymod`, `pyclass`, `pyfunc` and `imports` records; it never looks at
  `ast.Call`. So this is a missing extractor step, not a loader or query problem.
- The schema guide and the `query-codegraph` skill exist, but only a session started in this
  repository gets them. The MCP server's `get-schema` is a bare label list: no meanings, no
  directions, no known limits.

## Part A - Python CALLS (the first fix)
1. In `extract-py`, record each `ast.Call` inside a function: callee text, line, column, and a
   resolution tier:
   - `local`: a name defined in the same module;
   - `import`: a name bound by `import` / `from ... import`, resolved through the import table;
   - `self`: `self.m()` / `cls.m()` to a method of the enclosing class or a base found by name;
   - `name`: an attribute call that cannot be resolved without types (`obj.recompute()`).
     Keep it as a by-name record, not a guessed edge.
2. Load the resolved tiers as `(:PyFunc)-[:CALLS {n, sites, tier}]->(:PyFunc)` (same shape as
   the C++ edge plus `tier`). Load unresolved calls as edges to a `:PyExternal` (or an
   `:Unresolved` stub) carrying the name, so "callers of something named X" still works and is
   marked as approximate.
3. Add `test` to `:PyFunc` (from the file's `test` flag), so "tests for a function" works for
   Python.
4. Schema: change `code_analysis.yaml` and `docs/schema-guide.md` in the same commit. Add starter
   queries `21-python-callers.cypher` and `22-python-tests-for-function.cypher`, and keep
   `cg-check-queries` passing.
5. Proof: callers of `Mod.OpenSCAD.importCSG.checkObjShape` match `grep` at the loaded revision
   (9 call sites in 6 functions at 6019e3cd64: `p_group_action1`, `p_offset_action`, `fuse`,
   `p_difference_action`, `p_intersection_action`, `p_linear_extrude_with_transform`). Count
   per tier over the whole `freecad` project and report the share that stays `name`.
6. Later, decide: a type-aware indexer (scip-python, pyright, jedi) for the `name` tier. Measure
   how many unresolved calls it resolves on one module before adopting it.

### Part A result (2026-12-11, schema 0.5; step 3 of the boundaries plan)
Done as written, with one decision taken: calls that resolve outside the project, and
`name`-tier calls, are **not** loaded as edges. They stay in `python.jsonl`, and the boundary
lift (`docs/boundaries.md`) joins them to endpoints (`ep:py:FreeCAD.Vector`, ...). No ad hoc
stub nodes. Items:
1. Done: `pycall` records with the four tiers, plus `pyclass.base_ids` for `self` lookups
   through bases.
2. Done: `CALLS {n, sites, tier}` between `:PyFunc`, `:PyClass` and `:PyModule`.
3. Done: `test` on `:PyFunc` and `:PyClass`. The Python test rule was widened (`*Test/`,
   `*tests/`, `test_*.py`): 6,438 of 23,869 FreeCAD functions.
4. Done: schema, schema guide, starter queries 21 and 22.
5. Proved: the callers of `checkObjShape` match `grep` (9 sites in 6 functions). On FreeCAD
   (bee2c38680), 366,524 calls: local 9,166 (99% resolved), import 57,426 (30%), self 26,859
   (49%), name 273,073 (stays by name; about 194k are FEM test-mesh `addNode`/`addVolume`/
   `addFace`). 27,736 `CALLS` edges.
6. Still open: a type-aware indexer for the `name` tier, now weighed against the boundary lift,
   which resolves the C++ side by endpoints.

## Part B - FreeCAD-aware Python edges (after A)
- `(:PyFunc)-[:CREATES_OBJECT {line}]->(:DocumentObjectType)` from `addObject('<literal>')` in
  the type scan, which already reads `addProperty` calls. This links Python code to the type
  system: "who creates `Part::MultiFuse`".
- Python -> C++ binding edges (`*Py.xml` -> `*PyImp.cpp`; tool-tasks E). These are already
  planned in the layered-lenses work. Together with A they give a call path from a Python
  macro into C++.
- Framework dispatch (PLY grammar rules, Qt signal/slot, command registration): list the modules
  only, so a handler without callers is not taken for dead code. No edges yet.

## Part C - a graph that describes itself (decide, then build)
The aim: a session in any repository that can reach the graph knows what the graph holds,
what it does not hold, and how to ask, without reading this repository first.
1. **Schema as data.** Load the LinkML schemas into the graph as description nodes (label,
   meaning, keys, relationship direction, example query, known limits, the `graph-gaps.md`
   entries still open). A `:Run` already holds the counts. Then "what can you answer about
   Python?" is a query.
2. **A codegraph MCP server** (read-only) beside or in place of the generic Neo4j one, with
   tools named for the questions (`describe_graph`, `find_symbol`, `callers`, `callees`,
   `tests_for`, `co_changed`, `what_cannot_you_answer`). Each answer carries the revision, the
   tier or limit that applies, and the Cypher it ran. Logic stays in Python in `store` (no UI
   toolkit); the server is a thin host. The starter queries become the tools' bodies.
3. **Gap capture from the tool side.** When a tool returns nothing for a fact the schema says is
   not recorded, it says so ("Python calls: not recorded") instead of returning an empty list,
   and offers to append a `graph-gaps.md` entry.
4. Ship the `query-codegraph` skill and the schema guide with the server (an MCP resource or the
   tool descriptions), so they reach sessions outside this repository.

## Decisions for the owner
- Part A tiers: load `name`-tier calls as edges at all, or only keep them in the JSONL?
- Part C: extend the generic Neo4j MCP with resources, or write a codegraph MCP server (C2)?
- Order against the layered-lenses plan, which also adds L0 edges (binding edges, `Commit`).

## Done when
Part A is loaded and proved (item 5), the schema guide and starter queries cover it, the
2026-12-07 gap entries say what was fixed, and Parts B and C are either planned in
`docs/plans/` or deliberately deferred. Then this brief is `status: done` with `closed_by`.
