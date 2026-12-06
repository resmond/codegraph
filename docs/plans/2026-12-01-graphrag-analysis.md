# Plan: directed code analysis by a local LLM over the graph (`packages/llm-jobs`)

Status: **proposed 2026-12-01**, not started. Retrieval overlaps a planned graph-first
retrieval layer (vector entry points plus graph expansion): this plan starts with Cypher templates
and uses that layer once it exists. The questions it leaves open are listed in section 6 (Q1-Q5);
where results are kept (Q4) is not decided here.

## 1. Intent

A local open-weight LLM, served behind an OpenAI-compatible API, runs **unattended, directed
analyses** of a loaded project. Each job is a tight intent prompt plus a small context pack built
from the graph and the source at the loaded run's revision; the source tree is never pasted
whole. Outputs are records with full provenance, reviewed by Claude and a human for value and
implementation; accepted findings become refactor proposals and can go upstream through
`docs/dossier-template.md`.

Slower and better first: a large mixture-of-experts model with its experts in system RAM is
expected to suit this, so jobs take minutes. The measure is **findings that survive review per
hour**, not tokens per second.

Non-goals: no interactive chat; no edits to project source (as `cg-propose`); no writes to
Neo4j by the runner. Which machine serves the model is deployment configuration, not this
repository (CLAUDE.md rule 3).

## 2. Flow

```
job definition (intent + versioned prompt + context templates)
  -> target selection     Cypher: which symbols / files the intent applies to
  -> context pack         per target: Cypher templates (callers, callees, overrides, includes,
                          tests, co-change, churn) + source excerpts at the run's revision,
                          each excerpt labelled file:line
  -> prompt               intent text + pack + the output schema
  -> model                OpenAI-compatible endpoint from settings
  -> validate             structured output; every cited file:line and symbol checked
  -> run directory        JSON Lines records with provenance (resumable, like the extractors)
  -> review               Claude + human; accepted findings -> proposals
```

## 3. Design points

1. **Retrieval: fixed templates first.** Each job names its Cypher context templates, filtered
   by `project` like the starter queries, written against the schema guide (task C4). One prompt
   and one answer per target: reproducible, and the same packs can be given to two models to
   compare them. Later: the retrieval layer for entry points, and optionally model-driven
   requests for more context through the read-only MCP tools (`get-schema`, `read-cypher`) in a
   bounded loop.
2. **Read only.** The runner opens Neo4j with read transactions only. Community Edition has no
   roles, so there is no read-only database user; the guarantee is in the client. The one-writer
   rule (running-the-pipeline.md) is unaffected.
3. **Revision check.** Source excerpts come from the project checkout, which must be clean and
   at the loaded run's revision; refuse otherwise, as `cg-scan-types` and `cg-propose` do
   (`check_revision`). Generalise it per project (schema 0.4) rather than FreeCAD only.
4. **Small packs by design.** Target 5-20K tokens per job. Prompt processing is the slow part
   when model weights sit in system RAM; tight packs keep jobs to minutes. The pack builder
   reports its token count and trims by a fixed priority (target body, direct callers and
   callees, overrides, tests, then co-change and churn).
5. **Output is checked, not trusted.** The model answers in a fixed JSON shape: claim,
   evidence (list of file:line from the pack), confidence (low / medium / high), suggested
   change (tool + description, as `change` in existing proposals). The runner drops any finding
   whose evidence cites a line not in the pack or whose symbol key is not in the graph, and
   logs it.
6. **Provenance on every record** (Q3): project and run, model id and quantisation, job id and
   prompt version, hashes of the prompt and context pack, the input node keys. A finding can be
   reproduced, two models compared on identical inputs, and stale records found when the
   revision changes.
7. **Endpoint from settings**, like Neo4j's: environment variable or a section in the user config
   file; no built-in address.
8. **Per-job metrics** in the run directory: model, prompt tokens, prompt processing and
   generation speed, output tokens including reasoning, wall time. Joined with review outcomes,
   they give survivors per hour per model and job.

## 4. Fit with the existing packages

- New package `packages/llm-jobs`, deps: schema, store; HTTP client for the endpoint. Runs as a
  CLI and from the night run's queue (Q5). Record it in decisions.md §1 when the plan is
  approved.
- Results (Q4, open): the leaning is a per-project analysis dataset repository,
  loaded as an overlay (e.g. `:Insight` nodes linked to the facts, never treated as facts),
  rather than this repository's `annotations/`, which holds human judgements. Until Q4 is
  decided, records stay in the run directory; a reviewer turns an accepted finding into a normal
  refactor proposal (`proposal: llm-<job>`), so the existing review and dossier flow applies.
- Schema: the record type and any new proposal fields go in LinkML in the same commit as the
  code (CLAUDE.md, Layout).

## 5. Steps

1. [ ] One job end to end on one bounded module, by hand: write the templates, build the pack,
       run the model, read the answer. Decide the JSON shape from what comes back (with Q1's
       gold sets where they exist).
       *Started 2026-12-06:* `experiments/llm-pilot-dag/`, one question (what directly mutates
       the dependency graph?) over 58 `src/App` callers of the mutation primitives; first three
       answers checked against the source and correct. Precision: a hand check of 30 records.
2. [ ] Package skeleton: settings, pack builder (read transactions, revision check, token
       count), endpoint call, validation, run-directory writer, metrics; tests with recorded
       model answers (no live model in tests).
3. [ ] Record schema in LinkML (Q3).
4. [ ] Two models on the same packs (Q2); compare survivors per hour after review.
5. [ ] Night-run queue integration (Q5); results home once Q4 is decided.

## 6. Open questions

- **Q1. Gold sets.** Two or three pilot jobs with checkable answers (module summaries, per-class
  "responsible for" lines, commit-intent tags), each with a small hand-written gold set.
- **Q2. Model comparison.** Quality against the gold sets, throughput and memory per model and
  quantisation, on identical packs.
- **Q3. Record format and staleness.** The output record and provenance fields (in LinkML), and a
  rule for which records go stale when the project's revision changes.
- **Q4. Where results are kept.** A per-project analysis dataset repository (with the human
  annotations and filled dossiers) loaded as an overlay, or something simpler.
- **Q5. Scheduling.** Jobs in the night queue on the machine that serves the model, one heavy job
  at a time, read-only against the database, with a budget per night.
