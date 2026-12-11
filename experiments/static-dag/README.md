# Static answer to the dag-mutation question (boundaries plan, step 7)

The LLM pilot (`experiments/llm-pilot-dag`) asks models one question about 58 FreeCAD functions
in `src/App` that call a mutation primitive: *does this function's own body change the
document's dependency graph, and how?* Its fields are `mutates`, `mutates_via`, `directness`
and `conditional`, under prompt v4's rules. This experiment answers the same fields with no
model, from the graph and libclang's syntax tree, and scores the answers the way the pilot
scores its models. It then follows the question across the Python/C++ boundary
(`docs/boundaries.md` §3).

```bash
uv run python experiments/static-dag/classify.py     # ~1 min; checkout at the loaded revision
```
It writes `~/.cache/codegraph/llm-runs/<date>-dag-mutation-static/`: `records.jsonl` (the
pilot's record shape, plus the facts behind each answer) and `score.md`.

## Rules
- `mutates`: the kinds of the primitives the body calls (the graph's `CALLS`; the pilot's
  `KIND_OF` table).
- `mutates_via`: kinds that callees reach within two calls, not already in `mutates`.
- `directness`: `direct` when `mutates` is non-empty; `none` for constructors and destructors
  (the pilot's rule: the object is not in a document yet).
- `conditional`: `always` when executing the body is sure to call a primitive on every valid
  path. The walk over the syntax tree:
  - an `if` is sure when its condition is, or when both branches are;
  - `if (c) { ...; return; } rest` counts as `if (c) {...} else { rest }`;
  - loops, `switch`, `catch`, lambdas and the right of `&&` / `||` / `?:` are never sure;
  - invalid input does not count as a path: argument checks (`if (!obj) return;`, a
    validity test on a parameter), `throw`, and a Python binding's error return
    (`PyErr_...; return nullptr;`, or `return nullptr` from a `PyObject*` function).

## Results (2026-12-11, revision `bee2c38680`; the 12 target files are unchanged since the
pilot's `ca49333087`)
All four fields against Opus prompt v4, the pilot's reference, beside the models' own prompt-v4
runs scored the same way:

| Answerer | n | directness + mutates + conditional | all four fields | cost, time |
|---|---|---|---|---|
| Flash-Next (local) | 57 | 57 | 56 | -, ~100 s / target |
| Sonnet 5.5 | 58 | 54 | 53 | ~$0.4 |
| Haiku 5.5 | 58 | 55 | 53 | ~$0.03 |
| **static** | 58 | 52 | 52 | none, ~1 min for all |
| 9B (local) | 58 | 46 | 46 | -, ~12 s / target |

Per field (static): `directness` 58/58, `mutates_via` 58/58 (including the four targets where
Opus lists kinds reached through callees), `mutates` 55/58, `conditional` 53/58.

The six disagreements with Opus:
- **Changes made without a primitive call** (`mutates` 3, and `conditional` for the same
  functions): `Document::_removeObject` erases the object from the document's own maps (it *is*
  the primitive's implementation); `PropertyXLink::restoreLink` and `PropertyLinkList::setValues`
  set the link field directly (`_pcLink = lValue`). Opus reads the assignments; the static rules
  only see calls. Adding field writes to the facts (C++ assignments to members, not extracted
  today) would close most of this.
- **`DocumentPy::addObject`** (`conditional`): Opus `always`, static `some-paths`; the two
  `addObject` calls sit in branches of a type dispatch the walk cannot prove exhaustive.
- **`DocumentObjectPy::touch`** (`conditional`): Opus `some-paths` (touching a named property may
  not touch the object), static `always`: a meaning the rules cannot see.

**Caveat: the rules were tuned on these 58 targets.** The `conditional` walk went through four
rounds, each looking at that round's disagreements with Opus (53 -> 50 -> 52 -> 53). Agreement
with the other models moved with it, but none of them is a gold set. So 52/58 is an upper bound
until the rules are run on targets they were not tuned on (next steps, 1).

## Across the boundary (starter query 25)
With the boundary lift, a Python function's call to a binding reaches the same primitives:
`PyFunc -[:USES]-> Endpoint <-[:IMPLEMENTS]- C++ -[:CALLS*0..2]-> primitive`. On the
binding sample loaded today (seven TUs, `docs/boundaries.md` §3), 11 endpoints reach a primitive:
`App.Document.recompute` (1,275 Python functions use it, by name), `App.Document.addObject`
(1,114), `Part.show` (198, 23 exact), `App.Document.removeObject` (119), `Part.insert`,
`Part.open`, `App.DocumentObject.touch` / `purgeTouched` / `enforceRecompute`, ...
So the Python half of the question ("which Python code changes the graph?") is a graph query,
not a model job, once the lift runs on the whole of FreeCAD. Nearly all of these uses are by
attribute name (`doc.addObject(...)`): `pattern` links, whose `py_candidates` shows when the
project's own Python defines a method with the same name (e.g. `BuildingPart.addObject`).

## With control flow (2026-12-11, schema 0.7)
The `conditional` field from the C++ flow layer instead of the syntax-tree walk: a primitive
call is "always" when no path from entry to exit avoids every block that makes one, not counting
raising exits (`throw`, and `return NULL` from a `PyObject*` function: the Python C API's raise)
or returns from argument checks at the top (`guard`). The same question as starter query 31.
Two general rules, nothing tuned on these targets:

| Rule | agrees with Opus on `conditional` |
|---|---|
| one call's block `every_path` | 50 / 58 |
| one call's block `every_valid_path` | 51 / 58 |
| **the cut (any call's block, every valid path)** | **54 / 58** |
| the static walk above (tuned on these 58) | 53 / 58 |

Left: the three changes made without a primitive call (`Document::_removeObject`,
`PropertyLinkList::setValues`, `PropertyXLink::restoreLink`; the new `WRITES` facts see the
last one's `_pcLink = ...`), and `DocumentPy::addObject`'s type dispatch. The cut agrees with
Opus on `DocumentObjectPy::touch`, where the walk did not. Labeller: `flow_label.py` (no database or model: it reads an extract run with C++ flow), on the
pilot's 58: the same targets; directness 58, mutates 55, mutates_via 58, conditional 54, the
first three together 53 (the walk: 52). Its records pass `cg-check-results`. For the wider set
(the distilled-classifier brief, step 1):

```bash
uv run cg-extract-cpp --project freecad --match /App/ --flow-path src/App/ --flow-path 'src/Mod/*/App/' \
    --out ~/.cache/codegraph/runs/<date>-freecad-app-flow --workers 8
uv run python experiments/static-dag/flow_label.py ~/.cache/codegraph/runs/<date>-freecad-app-flow \
    --files 'src/Mod/*/App/'
uv run cg-check-results ~/.cache/codegraph/llm-runs/<date>-dag-mutation-flow-src-Mod-x-App
```

## Next
1. Score the rules on targets they were not tuned on: the same question for `src/Mod/*/App`
   (hundreds of functions), with Opus on a random 30 and a hand check of the disagreements.
2. Hybrid route: the static answer for every target; a model only where the rules cannot see
   (functions that write link fields directly, type dispatch) - six of 58 here.
3. After tonight's night run (schema 0.5 and the full lift): rerun query 25 on all of FreeCAD's
   bindings, and split the Python users into exact, precise pattern (`py_candidates = 0`) and
   ambiguous.
4. Field writes in `cg-extract-cpp` (assignments to members): the missing fact behind three of
   the six disagreements.
