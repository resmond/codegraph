---
id: brief-2026-12-02-llm-jobs-for-qt-graphkit-app
kind: brief
track: T2
status: journaled
read_first:
  - docs/plans/2026-12-01-graphrag-analysis.md
  - docs/schema-guide.md
---
# Brief: what qt-graphkit-app needs from `packages/llm-jobs`

**Journaled in the sift (2026-12-22, agreed by the owner):** kept as the ideas-journal entry "An LLM job runner for the app" (cadcam-kg `program/journal/ideas.md`, pipeline-and-graph; sift #16). Not active work: a brief comes from the entry when the owner decides to act on it.

**Acting repository:** codegraph. **Asked by:** qt-graphkit-app, the desktop graph browser that
shows codegraph's Neo4j graph (its `codegraph` preset). Its plan: qt-graphkit `docs/plan.md`,
"Queued: chat windows in the app".

## Context
The app has two chat windows over the graph view. The Claude chat explores the graph through
tools (describe the view, show, expand, select, named queries). The Local LLM window talks to the
same kind of OpenAI-compatible endpoint the plan names. The app's plan meant to give the Local
LLM window its own "operation" format (prompt, context query, model settings, output schema,
run record). That is this plan's **job definition**, so the app will not define its own: it
authors codegraph job definitions in the Claude chat and runs them through codegraph's runner.

## What the app needs (in addition to the plan's steps 1-2)
1. **Run one job on chosen targets.** A CLI (and Python) entry point that runs a job on one or a
   few targets given by node key, instead of the job's target-selection query: the user selects
   nodes in the graph view and runs a job on them. Same validation, run record and run-directory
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

## Addendum 2026-12-02: composed job definitions and results collections
The app will compose job definitions step by step in its Claude chat. The steps are target
selection, context templates, rendering, budget, and prompt and output schema, each with a
preview in the graph view. The same definition is used for an interactive run on chosen targets
and for a sweep over the whole target set. Terms:
- **named query**: Cypher with declared parameters.
- **parameter set**: named values for those parameters.
- **context template**: how one target's neighbourhood is gathered.
- **target set**: the uids a run selected, at one graph revision.
- **results collection**: what a run produces.

These items extend 1-4:

5. **Parts by reference.** A job definition may refer to named queries, parameter sets and
   context templates kept as separate files, instead of embedding them, so that job definitions
   can share them. The parts are found on a search path: a directory in the repository plus one
   the caller gives. Item 3's JSON Schema covers each kind of part.
6. **Part hashes in the run record** (its lineage; the records' `provenance` field). Each run
   records:
   - the job definition's version;
   - the hash of every part it used;
   - the target set and the graph revision.

   A changed part then shows which results collections it affects.
7. **Results collections the app can list and load.** A CLI entry point lists a project's runs
   (job, version, time, target count, status). Another returns one run's records, keyed by
   `uid` and revision (item 4), together with the staleness rule from Q3 / the record format,
   so the app can show a run as an overlay in its view.
8. **Trial queries.** A read-only entry point runs a target-selection query (a named query and
   parameter set, or Cypher while a job is being written) with a row limit and a timeout. It
   returns the target uids and a count, so the app can preview targets before a job is saved.

9. **Escalation instead of tool calls in sweeps.** The model is given no tools during a sweep.
   Instead, the output schema may carry an optional `needs` list, for example
   `{kind: callers, node: <uid>, why: ...}`. After the pass, the runner fulfils these requests in
   code and re-runs only those targets with a larger context pack, at most once. Both passes are
   recorded.
10. **Cache-aware prompts.** Each prompt is built so that the parts that change least come first:
    instructions and output schema, then context shared by a group of targets, then the
    target's own part. Targets that share context run one after another, for example all
    methods of one class. The inference server reuses the longest identical prompt prefix, so
    this ordering cuts the prompt reading that dominates a sweep's time.
11. **Sinks as load steps.** The run directory's records are the results collection and the
    primary record. Writing to files, Neo4j or other stores is a separate, idempotent load step
    that reads the run directory. The runner itself stays read-only to Neo4j and never writes to
    a store from inside the loop.
12. **Traversal plans and context policies.** Two new reusable part kinds, beside named queries
    and context templates.
    - A **traversal plan** says how a job walks the graph from its targets: the edge, the
      direction, the order (topological on an acyclic graph) and the passes (for example, up
      then down an inheritance graph).
    - A **context policy** says what each step sees:
      - pinned parts, which are always included;
      - a window graded by distance along the walk. Each distance gives a form: full source,
        an earlier step's result, or the name only;
      - a token budget, as a backstop.

    Each step may use earlier steps' results. Its run record names them by hash (lineage), so redoing one
    result shows which later ones are stale. Distance is shortest-path distance, with each node
    included once (multiple inheritance). Graphs with cycles need visited sets and depth limits.
13. **Plan preview (a dry run of the whole job).** For a job definition and its targets, without
    calling the model, report:
    - the step order;
    - each step's context pack size, counted with the server's tokenizer where one is
      reachable;
    - how much of each prompt can come from the server's cache;
    - the expected time, from given rates for prompt reading and token generation.

    The app shows this while a job is being built, and uses it to compare choices such as the
    cut-off distance. Item 2's pack preview is the per-target part of this.

14. **Immutable version files for job definitions and parts.** The app saves each change to a job
    definition or part as a new file that is never rewritten. This is the same convention as its
    work items: `<name>/v<n>-<4 hex>.<ext>`, where the random suffix stops versions saved on
    separate branches from colliding.
    - A version's front matter (or top-level fields) names its number and the version it is
      `based_on`.
    - A reference may pin a version (`<name>@v3-7c1e`) or take the latest, which is the highest
      number. A tie after a merge is reported, not guessed.
    - The run record (item 6) keeps the exact file of every job definition and part a run used.

Programme context for these items (decisions d4-d6, and the job builder that uses items 12-13)
is kept outside this repository.

## Done when
Items 1-14 exist with tests (recorded model answers, no live model), and the plan's section 4
names the app as a caller.
