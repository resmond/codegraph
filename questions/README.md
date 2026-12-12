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
