# Plan: directed code analysis by a local LLM over the graph (`packages/llm-jobs`)

Status: **proposed 2026-12-01**; step 1 started 2026-12-06; tiers and routing (section 7) added
2026-12-06. Retrieval overlaps a planned graph-first
retrieval layer (vector entry points plus graph expansion): this plan starts with Cypher templates
and uses that layer once it exists. The questions it leaves open are listed in section 6 (Q1-Q5);
where results are kept (Q4) is not decided here.

## 1. Intent

A local open-weight LLM, served behind an OpenAI-compatible API, runs **unattended, directed
analyses** of a loaded project. Each job is a tight intent prompt plus a small context pack built
from the graph and the source at the loaded run's revision; the source tree is never pasted
whole. Outputs are records, each with its full run record, reviewed by Claude and a human for value and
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
  -> run directory        JSON Lines records with their run record (resumable, like the extractors)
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
6. **A run record on every record** (Q3; the records' `provenance` field). Its lineage, what the
   finding was built from: project and run, job id and prompt version, hashes of the prompt and
   context pack, the input node keys. Its provenance, who, what and when: model id and
   quantisation, time, review. A finding can be reproduced from its lineage, two models compared
   on identical inputs, and stale records found by walking the lineage when the revision changes.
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
- **Q3. Record format and staleness.** The output record and its run record's fields (in LinkML),
  and a rule for which records go stale when the project's revision changes: a lineage question.
- **Q4. Where results are kept.** A per-project analysis dataset repository (with the human
  annotations and filled dossiers) loaded as an overlay, or something simpler.
- **Q5. Scheduling.** Jobs in the night queue on the machine that serves the model, one heavy job
  at a time, read-only against the database, with a budget per night.

## 7. Tiers and routing (added 2026-12-06)

Local models stay the subject of the research. Two cloud roles are added: **burst capacity**
for the same model, and a **higher tier** for hard or disputed targets. Rules decide which
target goes where. They live in Python in the job definition's route policy (ADR 0006), never
in a host, and **every record names its tier and the rule that sent it there**.

| Tier | Runs | Gets |
|---|---|---|
| 0 | Graph rules, no model | Cases the facts settle (e.g. a short wrapper that always calls a primitive) |
| 1 | Small model fully on a GPU (9B on amd-speech, homelab `gpu-mode.sh llm-jobs`), or Claude Haiku | Short functions |
| 2 | Large MoE model (Flash-Next on intel-beast; the same weights on a rented GPU for bursts) | The middle |
| 3 | Claude API (Sonnet / Opus) | Hard targets, escalations, sampled checks |

Rule kinds:
1. **Route on graph features**, before any model runs: line count, pack tokens, `[R]` callees,
   primitive call sites, templates and macros. FreeCAD 2026-12-06: 93,209 functions, median 4
   lines; 3,619 with 50+ lines, 494 with 150+. So the hard set is small and easy to select.
2. **Escalate on the outcome:** no JSON after one retry, invalid evidence, `confidence: low`, or
   two tiers disagreeing on `mutates` / `directness`.
3. **Sample:** a few percent of every lower tier also goes to tier 3. This measures each tier's
   agreement all the time, so the thresholds come from data.

Measure the simple alternative first: the strongest Claude model at low effort on everything
in the hard set. Build the cascade only where it clearly wins on cost at equal quality.

Cost and speed (2026-12-06; per target ~1.9K in / ~2.5K out, large targets ~5K / ~6K):

| Option | Per target | 3,619 large functions |
|---|---|---|
| Flash-Next, intel-beast | ~3 min | ~12 days nonstop |
| 9B, amd-speech | ~30 s | ~30 h |
| Claude Haiku 5.5 / Sonnet 5.5 / Opus 5.5 | ~$0.0015 / ~$0.03 / ~$0.06 | ~$10 / ~$250 / ~$500 (Batch API: half) |
| Rented B200, Flash-Next with batching | ~$6-10/h + ~$5 setup per session | estimated tens of dollars; worth it only for large batches |

Rules for the cloud:
- **Only projects marked `cloud_ok`** in their codegraph profile may be sent to a cloud API or a
  rented GPU. The public upstreams (FreeCAD, OpenSCAD, NodeGraphQt, LinuxCNC) qualify; anything
  private does not, by default. The flag is still to be added to the profiles.
- **A spending cap per run** (the runner stops at it) and the cost recorded on every record.
- **Claude answers are a reference, not the gold set.** They score the local tiers and choose
  which records a human reviews; the Q1 gold sets still come from human review.
- On the Claude API: structured outputs (a JSON schema) instead of parsing, `effort` instead of
  a reasoning budget, the Batch API for unattended runs. Caching helps only if the fixed prompt
  prefix is above the model's minimum, so keep a fixed primer first if it is not. Claude is a
  second runner backend on the Anthropic SDK, beside the OpenAI-compatible one that llama.cpp,
  Ollama and rented servers share.

First step (2026-12-06): the dag-mutation pilot's 58 targets on Claude Haiku 5.5, Sonnet 5.5 and
Opus 5.5 (about $5) as a three-level reference for scoring the 9B and Flash-Next records
(`experiments/llm-pilot-dag/`).
