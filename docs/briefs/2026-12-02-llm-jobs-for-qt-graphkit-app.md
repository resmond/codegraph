---
id: brief-2026-12-02-llm-jobs-for-qt-graphkit-app
kind: brief
track: T2
status: open
relates_to: [plan-2026-12-01-graphrag-analysis]
read_first:
  - docs/plans/2026-12-01-graphrag-analysis.md
  - docs/schema-guide.md
---
# Brief: what qt-graphkit-app needs from `packages/llm-jobs`

**Acting repository:** codegraph. **Asked by:** qt-graphkit-app, the desktop graph browser that
shows codegraph's Neo4j graph (its `codegraph` preset). Its plan: qt-graphkit `docs/plan.md`,
"Queued: chat windows in the app".

## Context
The app has two chat windows over the graph view. The Claude chat explores the graph through
tools (describe the view, show, expand, select, named queries). The Local LLM window talks to the
same kind of OpenAI-compatible endpoint the plan names. The app's plan meant to give the Local
LLM window its own "operation" format (prompt, context query, model settings, output schema,
provenance). That is this plan's **job definition**, so the app will not define its own: it
authors codegraph job definitions in the Claude chat and runs them through codegraph's runner.

## What the app needs (in addition to the plan's steps 1-2)
1. **Run one job on chosen targets.** A CLI (and Python) entry point that runs a job on one or a
   few targets given by node key, instead of the job's target-selection query: the user selects
   nodes in the graph view and runs a job on them. Same validation, provenance and run-directory
   records as a full run.
2. **Pack preview.** A dry run that builds the context pack for a job and target and reports it
   (sections, token count, what the priority trim dropped) without calling the model, so the
   app can show it while a job is being written.
3. **A JSON Schema for the job definition**, generated from the LinkML record (Q3) or written
   beside it, so the Claude chat can check a job file before saving it. The app keeps no copy of
   the format; it reads the schema from codegraph.
4. **Records keyed by `uid`.** Targets, input node keys and each finding's evidence symbols name
   graph nodes by `uid` (schema 0.4), which is how the app's codegraph preset identifies nodes,
   so it can highlight a finding's nodes in the view.

## How the app will call it
As a separate process (the CLI with JSON output), so the app does not import the package and
each side can change its internals. The app adds the target list and the endpoint from its own
settings; the runner's read-only Neo4j access and revision check apply unchanged. Interactive
runs on a single-slot server queue behind night-run jobs; the app waits for the slot.

## Order
The plan's step 1 (one job by hand) decides the JSON shape; items 1-4 fit into step 2's
package skeleton. Nothing here needs interactive chat in codegraph (still a non-goal).

## Done when
Items 1-4 exist with tests (recorded model answers, no live model), and the plan's section 4
names the app as a caller.
