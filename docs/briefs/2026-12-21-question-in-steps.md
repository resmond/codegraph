---
id: brief-2026-12-21-question-in-steps
kind: brief
track: T2
status: done
closed_by: codegraph@cfdfa85
read_first:
  - questions/README.md
  - questions/change-planning.toml
  - packages/store/src/codegraph_store/questions.py
  - docs/schema-guide.md
---
# Brief: a question made of several steps, as data

**Acting repository:** codegraph. **First of two.** The second is
**brief-2026-12-21-working-graph-engine-first-slice** in graphkit-core (`docs/briefs/`): a local engine that runs the steps,
joins their results in memory and works out the answer. This brief gives it the question and recorded results.

## The goal

> *If I change this FreeCAD object's `execute()`, what else is affected, which tests would notice, and who knows this
> code?*

The question is one file here, for any FreeCAD object type by name, that a program can run step by step without knowing
anything about FreeCAD.

## Why a new form

`questions/` holds questions that **one** query answers, each with its right answer. This one needs several, and a later
step takes its input from what an earlier one found.

## To build

1. **The form of the file.** For each step: a name, the question in plain words, the Cypher, where each input comes from
   (the person, or a column of an earlier step), what the columns mean as nodes and links, and its known limits.
2. **The question itself** in that form, from the queries below.
3. **Recorded results** for `PartDesign::Pad`: small, committed, naming the revision they came from, so the engine can be
   tested while the graph moves on every night.
4. **A check** that the steps still run on the loaded graph and that each input names a column that exists. Fit it into
   `cg-check-queries` or `cg-check-answers` if either suits.

**Not here:** joining the results, deciding which tests would notice, and the wording of the answer. That is the engine's
work. No new facts are extracted either.

## The steps, as done by hand for Pad

FreeCAD at `d24e6c55fc`, 2026-12-21; each query took at most about 0.3 s.

| Step | Asked | Input | Found |
|---|---|---|---|
| 0 | Which function is the type's `execute()`? | the type | `PartDesign::Pad::execute`, `FeaturePad.cpp:121` |
| 1 | What does it call? | step 0 | of substance, only `PartDesign::FeatureExtrude::buildExtrusion` |
| 2 | Who else calls that? | step 1 | `PartDesign::Pocket::execute` |
| 3 | What does it call in turn, and how many callers has each? | step 1 | 52 named project functions; three have no other caller |
| 4 | What does it write? | step 1 | `Shape`, `AddSubShape`, `Direction`, `rawShape`, `Tag`, and a logging variable |
| 5 | Which tests create the type? | the type | 78, in 25 files |
| 6 | Which tests create the other types found? | step 2 | Pocket: 10, of which 4 create no Pad |
| 7 | Who knows the files? | steps 0 and 1 | `FeaturePad.cpp`: 104 commits, 27 authors; `FeatureExtrude.cpp`: 79 commits, 22 authors |

```cypher
// 0: from a type to its execute() (turn it round to get from step 2's functions to their types)
MATCH (t:DocumentObjectType {type_name:$t})-[:IMPLEMENTED_BY]->(c)-[:CONTAINS]->(f:Function {name:'execute'})
RETURN f.qname, f.file, f.line
// 1, 3: callees. For 3, count each callee's callers too
MATCH (f:Function {project:'freecad', qname:$q})-[r:CALLS]->(g:Function) RETURN DISTINCT g.qname, r.n
// 2: callers
MATCH (f:Function {project:'freecad', qname:$q})<-[:CALLS]-(c) RETURN DISTINCT c.qname
// 4: fields written
MATCH (f:Function {project:'freecad', qname:$q})-[r:WRITES]->(x) RETURN x.qname, r.ops
// 5, 6: tests that create a type
MATCH (c)-[:CREATES]->(:DocumentObjectType {type_name:$t}) WHERE c.test RETURN coalesce(c.qname, c.id), c.file
// 7: history
MATCH (f:File {project:'freecad', path:$path}) RETURN f.commits, f.authors, f.top_authors, f.last
// the loaded revision
MATCH (r:Run {project:'freecad'}) RETURN r.rev, r.loaded
```

## Known limits to write into the steps

- **Creation by a name in a variable is not seen.** The Pad command creates a Pad, but the graph shows no creator outside
  the tests (`docs/graph-gaps.md`, 2026-12-21).
- **`execute()` is called through the virtual method** on a recompute, so no test reaches it over `CALLS`. "The test
  creates the type" is used in its place.
- **History is per file,** not per function, with only the top three author names.
- **Some types inherit their `execute()`.** Step 0 returns nothing for `Part::Cut`. Follow the base class, or say so.
- **Overloads share a `qname`;** `usr` tells them apart. The queries above use `qname` for reading ease.

## For the owner to decide

**The form of the file:** show one draft, the Pad question, before building the check on it. Decide with it whether it
lives in `questions/` or beside it, and whether steps can reuse the starter queries by name.

## Done when

- The question is one file, its check passes on the loaded graph, and it runs for `PartDesign::Pad` and `Part::Cut`.
- The Pad results are recorded with their revision, and agree with the table above or the difference is explained.
- The form is described where someone writing a second question would look.
- The engine's brief can start from it without anything else from here.

## Closed 2026-12-21

- **The question:** `questions/in-steps/change-execute.toml`. **The form:** `questions/README.md`, "Questions in several
  steps". **Pad recorded:** `questions/in-steps/recorded/change-execute.PartDesign-Pad.json`, at `d24e6c55fc`.
- **The check** is part of `cg-check-queries`; the form is also checked by the tests, without a database.
- **The Pad results agree with the table above.** `buildExtrusion` calls 55 functions with 52 names: overloads.
- **Eight steps, named, not numbered 0 to 7.** Step `types` is new: which types run the same `execute()`. `Part::Cut`
  inherits `Part::Boolean::execute` and shares it with four others.
- **Helpers are not followed:** step `shared` leaves out functions with more than `few` callers (5 by default), because
  Cut's `execute()` calls some with hundreds.
- **For the engine:** `tests` has one row per test and type, 88 for Pad and Pocket, which are 82 tests.
