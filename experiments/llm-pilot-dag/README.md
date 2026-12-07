# Pilot: what directly mutates the dependency graph? (llm-jobs, step 1)

The first job of `docs/plans/2026-12-01-graphrag-analysis.md`, done by hand (its step 1): one
question, one bounded target set, small context packs, a local model, and a hand check of
precision. Its output is also the first set of **tags** (meaning judged by a model, with
provenance and a review state). qt-graphkit's perspectives (its D25) show them on the same
test bed, so the view and the analysis are refined together.

## The question
*Does this function's own body change the document's dependency graph, and how?*
Three kinds of change:
- **objects**: it adds or removes document objects;
- **links**: it changes which objects link to which (link properties, expressions, broken
  dependencies);
- **recompute-state**: it changes what must be recomputed (`touch`, `purgeTouched`,
  `enforceRecompute`, or a Touch status bit).

Directness:
- **direct**: the function's own body does it;
- **indirect**: it only does so through a project function it calls;
- **none**.

## Targets
Functions in `src/App/` (not test code) that call one of these mutation primitives directly:
- `App::DocumentObject::touch`, `purgeTouched`, `enforceRecompute`;
- `App::Document::addObject`, `removeObject`, `breakDependency`;
- `App::PropertyLink::setValue`, `App::PropertyLinkList::setValues`.

On the graph loaded 2026-12-06 that is 58 functions, with a median of 21 lines. The graph alone
says that each one calls a primitive. The model judges:
- whether the call really changes the graph or is guarded away;
- which kind of change it is;
- whether it happens always or only on some paths;
- what the function is for, in one line.

## Context pack (per target, ~1-4K tokens)
- the target's signature, location and source at the loaded revision, with line numbers;
- its project callees (up to 40), each marked if it is a primitive, or reaches one within two
  calls (then with the primitives it reaches and their kinds);
- its class, when it is a method.

## Output (one JSON object per target)
`mutates` (list of kinds), from prompt v3 `mutates_via` (kinds that only a called [R] function
changes, read from the primitives the pack lists for it; the review of 2026-12-07 in
`results-2026-12-06.md` says why), `directness`, `conditional` (always / some-paths), `summary` (one
line, at most 25 words), `evidence` (list of `file:line` inside the target), `confidence`
(low / medium / high).

The runner checks the output: an evidence line outside the target's range is dropped and the
record marked `invalid_evidence`. Records go to
`~/.cache/codegraph/llm-runs/<date>-dag-mutation/records.jsonl`, with provenance:
- project, run revision;
- model id, prompt version;
- hashes of the prompt and the pack;
- the target's `uid`;
- token counts and timings.

## Run
```bash
# endpoint: an OpenAI-compatible server (llama.cpp), e.g. through an SSH tunnel
export LLM_URL=http://127.0.0.1:8080
uv run python experiments/llm-pilot-dag/run.py --limit 3   # look at three first
uv run python experiments/llm-pilot-dag/run.py             # all; resumable (skips done uids)
```
The FreeCAD checkout must be clean and at the loaded run's revision. `--only <file>` runs just
the targets whose uids the file lists, one per line (e.g. `disputed-v2.txt`: the 23 where some
model's prompt-v2 answer differs from Opus's); `claude_ref.py` takes it too.

A reply with no JSON answer (so far always a thinking model that ran out of tokens) is asked
again once, with twice `--max-tokens`. Give the server's context size (`--ctx` or `$LLM_CTX`,
e.g. 16384 for the 9B) so the retry's budget stays inside it; if no larger budget fits, there is
no retry. A target still without an answer is recorded with `escalate: true`, for the next tier.
On resume, a target counts as done when its last record has an answer or is marked `escalate`.
Records without an answer from before the retry existed are asked again, and the new record is
appended; readers (`compare.py`, `handcheck.py`) use each target's last record.

`--model` (or `$LLM_MODEL`) picks the model when the endpoint serves several (Ollama lists every
pulled model). A run directory holds one model's records: the runner refuses to add another
model's records to it, so give each model its own `--out`.

First-stage model on amd-speech (homelab brief 2026-12-06, step 3): homelab's
`scripts/gpu-mode.sh llm-jobs` stops speech and loads `qwen3.5:9b-allgpu-ctx16k` (all on the GPU,
16K context); `gpu-mode.sh back` restores the previous mode.
```bash
export LLM_URL=http://<amd-speech>:11434 LLM_MODEL=qwen3.5:9b-allgpu-ctx16k LLM_CTX=16384
uv run python experiments/llm-pilot-dag/run.py --out ~/.cache/codegraph/llm-runs/2026-12-06-dag-mutation-qwen3.5-9b
```
Ollama's OpenAI endpoint returns no llama.cpp `timings`, so those records have token counts and
wall time but no prompt/generation rates.

## Check (precision)
Review a random 30 of the answered records by hand against the source:
```bash
uv run python experiments/llm-pilot-dag/handcheck.py sample    # latest run; -n 30 --seed 1
# read handcheck.md, fill in review.toml (both in the run directory)
uv run python experiments/llm-pilot-dag/handcheck.py score     # -> review.jsonl + precision
```
`handcheck.md` shows each record's answer and evidence beside the function's source at the
run's revision (taken from git, so the checkout may have moved on); evidence lines are marked
`>`. In `review.toml` each record gets a verdict:
- `accepted`: right as it stands;
- `corrected`: partly right; `corrected` holds the fields that should have been different;
- `rejected`: wrong.

`score` writes one review record per verdict to `review.jsonl` - uid, symbol, anchor (file,
lines, source hash), job, prompt and pack hashes, revision, verdict, corrected fields, reviewer,
note - and prints strict precision (accepted) and lenient precision (accepted or corrected).
An existing `review.toml` is never overwritten without `--force`. Records with no answer
(`no_json`) are counted, not sampled. 2-3 prompt rounds; the prompt's version is in every
record.

## Claude reference run (plan section 7)
`claude_ref.py` sends the same targets, packs and prompt to Claude models through the Anthropic
SDK. That gives a three-level reference (Haiku, Sonnet, Opus) for scoring the local tiers. The
reference is not the gold set: review still decides.
- Answers are constrained by a JSON schema (structured outputs), so there is no `no_json` from parsing.
- `--effort` (default `medium`) sets the thinking depth.
- Server-side refusal fallbacks are on for Sonnet and Opus.
- One run directory per model, `<date>-dag-mutation-<model>`, resumable.
- Every record has `cost_usd`, and the run stops at `--budget-usd` (default 6).
```bash
ant auth login        # once (or set ANTHROPIC_API_KEY)
uv run --with anthropic python experiments/llm-pilot-dag/claude_ref.py            # all three models
uv run --with anthropic python experiments/llm-pilot-dag/claude_ref.py --models claude-haiku-5-5 --limit 3
```
Only `cloud_ok` projects go to a cloud API (plan section 7); FreeCAD is public.

## On the model server (homelab brief 2026-12-06 server-runs-and-travel, Part A)
Jobs run on intel-beast as user units via `scripts/llm-job.sh`, so they keep going with the NUC
off. The wrapper pins a FreeCAD worktree at the graph's revision (the pipeline's checkout follows
`main`) and passes it to the job as `CODEGRAPH_FREECAD_ROOT`. Settings and keys go in
`~/.config/codegraph/llm.env` (mode 600).
```bash
scripts/llm-job.sh start claude-ref -- uv run --with anthropic python experiments/llm-pilot-dag/claude_ref.py
scripts/llm-job.sh status          # from anywhere: SSH, or Remote Control on a phone
scripts/llm-job.sh logs <unit> -f
```
Where the host runs homelab's hwlog service, `status` also shows the job's energy: the host's
GPUs and CPU package over the job's time (the model server included; a model on another machine is
not in it), kept as `<unit>.energy` when the job ends. On intel-beast the CPU package counter reads
a constant ~2 W, so its figure is the GPUs' only.
