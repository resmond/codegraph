---
id: brief-2026-12-23-question-tools-over-mcp
kind: brief
track: T2
status: open
relates_to: [brief-2026-12-07-python-calls-and-self-describing-graph, adr-0006, adr-0010]
read_first:
  - ~/projects/cadcam-kg/docs/decisions/0010-tool-surfaces.md
  - docs/briefs/2026-12-07-python-calls-and-self-describing-graph.md
  - docs/schema-guide.md
  - questions/README.md
  - questions/in-steps/change-execute.toml
  - experiments/text-to-cypher/README.md
  - experiments/text-to-cypher/results-2026-12-12.md
---
# Brief: tools named for questions, over codegraph's own MCP server

**Acting repository:** codegraph. **Origin:** the owner, 2026-12-23, after a comparison with graphify
(github.com/Graphify-Labs/graphify, Apache 2.0). Takes up Part C, items 2 to 4, of
brief-2026-12-07-python-calls-and-self-describing-graph; its item 1 (the schema as nodes in the graph) is not
part of this. That codegraph gets its own read-only server is decided (2026-12-07), and ADR 0010's eight rules
apply to it: this is the first row of its table of changes.

## The aim
A model, Claude or a local one, gets a right and consistent answer about an indexed project without first
learning our schema. Fewer tokens is one result; accurate answers, and plain words about what is not known,
matter more.

## Why now: what was measured
| What | Measured |
|---|---|
| Guidance to read before a first query (two skills and the schema guide) | 32,000 characters, about 8,000 tokens |
| Local model (Qwen4-35B-A3B) writing its own Cypher, 2026-12-12 | 8 of 32 right with the guide, 10 with the starter queries as well |
| Claude, with and without the guide (R14, 4 questions) | 4 of 4 both ways; 14 queries against 21 |
| A misspelt property in a query | no rows and no error, which reads as "nothing calls this" |

Size of one answer, FreeCAD 984d1a3384, at 4 characters a token (2026-12-23). The text search is a plain `git grep`
for the name; a well-aimed pattern does better, if the model knows it:

| Question | Text search | graphify 0.9.132 | This graph |
|---|---:|---:|---:|
| Who calls `checkObjShape`? | 190 | 145 | 155 |
| Who calls `enforceRecompute`? | 650 | no callers found | 265 |
| Which Part classes override `execute`? | 21,000 | none found | 1,100 |

So the gain is small for a rare name, and large for a common name or a question about structure.

## The task
1. **The first three tools, then stop and measure:**
   - `find_symbol`: a name, in any project or one, to the symbols it can mean;
   - `callers`: who calls it, with call sites;
   - `before_change` (name open): in one call, the definition, callers, overrides, likely tests, recent changes
     and findings. Look first at what exists: `questions/in-steps/change-execute.toml`, `cg-tests-for`, `cg-when`
     and the `:Finding` nodes. It joins them and does not write them again.

   `overrides` and `tests_for` as tools of their own only if the measurement asks for them. Raw read-only Cypher
   stays available beside the tools.
2. **What every answer has:**
   - the count, the first items and how to get more, within ADR 0010's limit (8,000 characters to start with);
     what was left out is said and grouped ("12 of 140, by module");
   - the source lines at each site, so that the file need not be opened afterwards;
   - the revision, the limits that apply and the Cypher that ran.
3. **Four different replies, never one empty list:** found; none; *not recorded* (the schema does not hold this
   kind of fact, with an offer to add a `docs/graph-gaps.md` entry); *ambiguous* (the candidates, to pick from).
   A name that several symbols share is never guessed.
4. **A text-search cross-check** on `callers`: search the source at the loaded revision for the name, and list
   lines with no call in the graph as "seen in text, not in the graph". They are leads, not callers.
5. **Where the code goes** (ADR 0006): the logic in a Python module that can be tested without a server; the MCP
   host thin over it. No machine names or paths in the repository.
6. **The guidance travels with the server:** which questions it answers in the server's instructions, the schema
   guide on request. The `code-graph` and `query-codegraph` skills then shrink to pointers.
7. **Last, and only if the measurement favours the tools: a hook** that suggests the graph when a model starts a
   text search in an indexed project. It suggests and does not block. It belongs with the user-level Claude
   setup in homelab, so it gets a brief of its own there.

## The measurement
Whole tasks, not the size of single answers. It also settles research question R32 (generic Cypher or
question-shaped tools).

- **Three ways to answer:** text search and file reading only; today's route (skills, guide, Cypher); the new tools.
- **Two kinds of model:** Claude, and the local model on llama.cpp. The local one probably gains most: it has less
  room for the guide and writes Cypher less well. In this measurement it calls tools in a loop; that does not change
  the rule that a sweep gets none.
- **The questions:** those in `questions/` that the three tools can bear on, the held-out ones in
  `experiments/text-to-cypher/`, and some known gaps, where the right reply is "not recorded".
- **Count:** right answers (recall and precision, as `cg-check-answers` does), wrong answers given with
  confidence, turns, total tokens and time. Repeat each run: one run cannot show whether answers are consistent.
- The local runs go in the night queue unless the owner asks for them by day.
- Write down what would count as better before the first run, and show it to the owner.

## For the owner to decide, in the session
- The name of `before_change`, and which of its parts come first when the answer must be cut.
- Which local model and settings to measure with.

## Done when
- The three tools answer over MCP from a Claude Code session outside this repository, and from the local model.
- Tests cover the four replies, the stated cut and an ambiguous name; a test holds the size of the definitions and
  checks that every parameter is described (ADR 0010, rule 8).
- The measurement is written up beside `experiments/text-to-cypher/`, with a recommendation: keep, change or add
  tools, and whether the hook is worth it.
