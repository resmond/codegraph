---
id: brief-2026-12-11-revision-time
kind: brief
track: T2
status: done
closed_by: codegraph@d4d7a25
read_first:
  - ~/src/qt-graphkit-app/research/2026-12-11-temporal-graphs.md
  - docs/running-the-pipeline.md
  - docs/extraction-tools.md
  - docs/schema-guide.md
  - packages/schema/linkml/code_analysis.yaml
---
# Brief: revision time (facts that know which commits they hold for)

**Acting repository:** codegraph. **Origin:** a conversation with the owner on temporal graphs
(2026-12-11, qt-graphkit-app research note above, Part 1); elevated as T2 (cadcam-kg roadmap
item 24).

## The question to answer
"When did this call (include, override, ...) appear, and what changed with it?" Today the graph
keeps only "now": `cg-load` replaces a project's facts on each load, and history is per file
only (`cg-extract-git`: churn, co-change). `Commit` and `Repository` are `status: planned` in the
schema.

## Approach (from the research note; to be checked, not prescribed)
- **Revision time**, anchored to commit order, not wall-clock time.
- **Compare, don't replace**: at load, compare with the project's previous load; close facts that
  disappeared and open new ones ("invalidate, don't delete", as Graphiti does), so each fact
  carries `[from_commit, to_commit)` as half-open interval properties. `Commit` nodes hold dates
  and authors.
- Queries "as of" a commit filter on the interval; the current graph is the open intervals, so
  today's queries keep working with one added condition (or a view of the open facts).
- Record time (when we loaded it) is a separate axis; keep room for it, do not build it yet.

## Steps (burn-down)
1. Measure first: how many facts change between two consecutive night runs of each project, and
   the database growth per month if closed facts are kept.
2. Schema: interval properties on fact nodes and relationships; `Commit` from planned to in use
   (`RUN_OF`); ADR 0007 check (how Kythe, SCIP and git-history tools name and shape this).
3. Loader: compare-and-close on one project (NodeGraphQt, the smallest) on a scratch database
   (intel-beast); counts against a plain replace must match for the open facts.
4. The night run: only after 3 passes and with the owner's go-ahead, since it changes what the
   23:30 run does; the one-writer rule applies.
5. Starter queries: "as of" a commit, and "what changed between two commits" for a symbol.

## Progress
- **Step 1 done (2026-12-12):** `experiments/revision-time/`, results and a changed design (a ledger
  beside the graph instead of closed facts inside it) in `docs/plans/2026-12-12-revision-time.md`;
  agreed by the owner.
- **Steps 2, 3 and 5 done (2026-12-12):** `packages/history`, `since` in the schema, starter queries
  41 and 42, `cg-when`. Step 4, the night run, waits for the owner's go-ahead.
- **Step 4 done:** the night run has a history step per loaded project, after the structure step (`d4d7a25`); try
  runs keep their ledger apart (`5feb11b`). On 2026-12-21 it dated 13,427 FreeCAD facts. Closed 2026-12-21.

## Not in this brief
The time slider, "as of" as a context in the view (research note T3) and bitemporal record time
(T8): future considerations in roadmap item 24.
