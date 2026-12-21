---
id: brief-2026-12-21-question-hangs-together
kind: brief
track: T2
status: done
closed_by: codegraph@c1551fa
read_first:
  - questions/README.md
  - questions/in-steps/change-execute.toml
  - packages/store/src/codegraph_store/steps.py
  - packages/structure/src/codegraph_structure/rules.py
  - docs/plans/2026-12-11-structure-layer.md
  - docs/schema-guide.md
---
# Brief: does a module hang together the way its folders say? (a question in steps)

**Acting repository:** codegraph. **First of two.** The second is
**brief-2026-12-21-working-graph-engine-second-slice** in graphkit-core (`docs/briefs/`): its engine groups the files
itself, two ways, and compares both with the folders. This brief gives it the question, as data, and recorded results.
It follows **brief-2026-12-21-question-in-steps** (done), whose form it uses.

## The goal

> *Does a module hang together the way its folders say?*

One file in `questions/in-steps/`, for any module by name, that fetches what a grouping needs and nothing that a way of
looking decides: the module's files, the links between them, and the files changed together. No clustering here.

## Why

`cg-structure` writes 163 `:Cluster` nodes and `cluster` on each `:File`. A grouping changes if we change how we
choose to look at the code (the weights, the algorithm, the seed, the resolution), so it is a way of looking, not a
fact. The engine will work groupings out locally from facts; this question gives it those facts. Whether the
`:Cluster` nodes then stay is decided after the engine's slice, not here.

## To build

1. **The question** (`questions/in-steps/hangs-together.toml`), from the steps below. Inputs: `module` (as `File.module`
   holds it, or a path prefix: settle which while writing it) and `together` (fewest shared commits for a co-change
   pair, default 3).
2. **Each step says which part of the answer it feeds.** A new optional key, `part`, on each `[[step]]`, from a small
   fixed list that both questions use (proposed: `subject`, `reach`, `shared`, `members`, `links`, `history`, `tests`;
   settle the list with the owner on the draft). Add it to `change-execute.toml` too, and to the README's table and
   `steps.parse`. Then the engine needs no code for one question.
3. **Recorded results** for `Mod/PartDesign` at the loaded revision (`--record`), committed beside Pad's.
4. **The check:** `cg-check-queries` runs its examples (`Mod/PartDesign`, `Mod/Part`).

**Not here:** grouping, comparing, wording the answer: the engine's work. No new facts are extracted, and
`cg-structure` does not change.

## The steps, sized by hand for PartDesign

FreeCAD at `d24e6c55fc`, 2026-12-21.

| Step | Asked | Found | Time |
|---|---|---|---|
| files | The module's source files: path, folder, unit, and today's `cluster` (to compare against, not to use) | 359 files (tests and generated left out), 247 with a cluster | 0.02 s |
| links | Links between its files, by kind (`CALLS`, `INHERITS`, `REFERENCES`, `READS`, `WRITES`, `USES_TYPE`) with how many of each | 1,622 rows; 628 pairs of units, 137 units | 0.5 s |
| together | Pairs of its files changed in the same commits (`CO_CHANGED`, `n` at least `together`) | 2,251 pairs | 0.05 s |
| history | Commits and authors per file, as in `change-execute` | (to size) | - |

The links step returns file pairs and counts, not one row per symbol. `rules.py` says which kinds count and how much
(`WEIGHTS`); the step returns the kinds and lets the engine weigh them, so the weights stay a way of looking.

## Known limits to write into the steps

- **Python links are fewer than the code has** (calls that could not be resolved), so Python files look looser than
  they are. Python relationships may have other names: check the schema guide.
- **Files changed together** is a stand-in for belonging together, and old renames split a file's history.
- **`cluster` is numbered anew at every load:** compare groupings by their members, never by id.
- **Only files under `src/`** have a unit and a cluster (structure plan, section 5).

## For the owner to decide

1. **The list of parts** (point 2), on the draft, before the check is built on it.

## Done when

- `hangs-together.toml` runs for `Mod/PartDesign` and `Mod/Part`, and `cg-check-queries` passes.
- `change-execute.toml` names its parts, and its recording still reads.
- PartDesign's results are recorded with their revision.

## Closed 2026-12-21

- **The question:** `questions/in-steps/hangs-together.toml`, four steps: `files`, `links`, `together`, `history`.
  **Recorded:** `questions/in-steps/recorded/hangs-together.Mod-PartDesign.json`, at `d24e6c55fc` (about 690 KB, one row
  per line, nearly all of it file paths; recorded in full at the owner's word).
- **`module`** is the module as `File.module` holds it (`Mod/PartDesign`), not a path prefix.
- **Parts** (owner, 2026-12-21): `subject`, `reach`, `shared`, `members`, `links`, `history`, `tests`; optional on a step,
  checked by `steps.parse`, named on every step of both questions, described in `questions/README.md`.
- **A link's type can come from a column** (`type = { column = "kind" }`): `links` returns six kinds.
- **No weights:** `links` returns, per pair of files and kind, `links` (how many) and `ns` (the uses of each), so any
  weighting can be worked out, `cg-structure`'s included.
- **Differences from the table above:** `links` has 1,619 rows, not 1,622, because symbols whose file says nothing (a class
  only declared, an alias repeated in several files) are left out, as `cg-structure` does. `together` has 2,209 pairs,
  not 2,251: the other 42 include a test file. `history` has 359 rows.
- **Python base classes** are names in a list, not links, so they are not in `links` (written into its limits).
