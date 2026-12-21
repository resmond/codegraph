# Questions with known answers

Real questions about the indexed projects, each with the Cypher that answers it and the right
answer, found **without the graph**. `uv run cg-check-answers` asks them all and scores the graph's
answers; the night run does it after each load (step `answers`, details in `answers.json`).

`cg-check-queries` shows that a query still runs. This shows that the answer is right, and where the
graph falls short. What it does not show: whether a person or a model would have found the query.
The same questions, asked in plain words, can be used to measure that.

| File | Goal |
|---|---|
| `understanding.toml` | What is this, what is it made of, what does it do |
| `change-planning.toml` | Who calls it, what breaks, which tests, what moves with it |
| `integration.toml` | Where languages, programs and modules meet |

## One question
```toml
[[question]]
id = "python-callers-checkobjshape"
ask = "Which lines call importCSG.checkObjShape?"      # in plain words
goal = "change-planning"
project = "freecad"                                     # $project in the Cypher
from = "graph-gaps 2026-12-07, FreeCAD issue 31390"     # where it was really asked
cypher = """... RETURN one column"""
text = { find = '\bcheckObjShape\(', in = ["src/*.py"], not = '\bdef ' }
```
`answer` says what one value looks like, for whoever must write the query from `ask` alone (e.g.
`experiments/text-to-cypher`). It is needed with `expect` and `give = "match"`.

The right answer is one of:
- **`text`**: a search (`git grep -P`) of the source **at the loaded revision**, so it follows the
  code. `in` takes git pathspecs, `not` drops lines, `give` says what to compare: `line`
  (`path:line`, the default), `file`, `match` (the pattern's first group) or `function` (`path::name`
  of the Python function around the line). Finding nothing is an error, never a pass.
- **`expect`**: a fixed list, with `checked` saying how it was checked and at which revision. For
  what text cannot answer. On a project that moves it can go out of date: read the code before
  blaming the graph.

`north_star = true` marks a question that stands for what the graph is for.

## Gaps
A question the graph cannot answer fully yet stays in, with the reason in `gap` and what it does
reach as `recall` and `precision` (the floor). Its Cypher may use names that do not exist yet.

| Verdict | Means | Do |
|---|---|---|
| `ok` | exactly right | - |
| `gap` | at its floor | - |
| `better` | above its floor | raise the floor, or drop `gap` |
| `WORSE` | below its floor, or no longer right | read `--details`: is the graph wrong, or the expected answer? |
| `ERROR` | could not be scored | a stale pattern or a broken query |
| `skip` | project not loaded | - |

`WORSE` and `ERROR` make the command, and the night run's step, fail.

## Adding one
1. Take a question somebody really asked: `docs/graph-gaps.md` first.
2. Find the answer in the source before running the Cypher. If the two differ, decide which one is
   wrong by reading the code. Never copy the graph's answer into `expect`.
3. Keep the text search narrow enough to be right (one module, an unusual name).

## Questions in several steps
`in-steps/*.toml`, one question per file: for a question that takes several queries, where a later one
starts from what an earlier one found. Whoever runs it needs to know nothing about the project: run the
steps in order, pass each its inputs. There is no right answer beside it; joining the results and wording an
answer is for whoever runs it. Examples to copy: `in-steps/change-execute.toml` (what a change reaches) and
`in-steps/hangs-together.toml` (the facts for grouping a module's files).

The file has `id`, `ask`, `goal`, `project` (`$project` in every step), `[inputs]` (what the person gives:
`ask`, and a `default` if it need not be given) and `examples` (inputs that the check runs). Each `[[step]]` has:

| Key | Says |
|---|---|
| `id`, `ask` | its name, and its question in plain words |
| `part` | which part of the answer it feeds, one of `subject` (what was asked about), `reach` (what it leads to), `shared` (what else uses the same code), `members` (what something is made of), `links` (the links between them), `history` (commits and authors), `tests` (tests that would notice). The same words in every question, so that whoever puts an answer together needs no code for one question |
| `inputs` | for each `$name` in the Cypher, where it comes from: `"inputs.<name>"` (one value), or `"<earlier step>.<column>"`, the list of that column's distinct values; a list of columns gives all of them together |
| `cypher` | read-only, and ordered down to a unique column, so that two runs compare. Written out here: the starter queries hold example values and are laid out for people |
| `nodes` | which columns make a node: `key`, `label`, and in `about` the columns that describe it (`{ file = "callee_file" }`: its property `file` is in the column `callee_file`) |
| `links` | which columns are the two ends of a relationship (`from`, `to`, `type`: a name, or `{ column = "kind" }` when a column holds it), and `about` it. An end may be a node of an earlier step |
| `limits` | what the step cannot see, to be shown beside its results; `[]` if nothing is known |

Every column returned must be described, and every one described must be returned. Use `uid` as the key
where there is one.

- **Check:** `uv run cg-check-queries` runs the examples. The first step must find each example, and every
  step must find something in at least one. The tests check the form without a database.
- **Run one:** `uv run python -m codegraph_store.steps change-execute type=Part::Cut` prints the rows as JSON.
- **Recorded results:** `in-steps/recorded/` holds the rows of one run with their revision, to test a
  program that reads this form while the graph moves on. They are not the right answer for today's
  code. Record again (`--record FILE`) only when the steps change. Named `<question>.<inputs>.json`.
