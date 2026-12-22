# Code-paths in the graph: what levels 1 and 2 answer, and whether to go on

Write-up for step 5 of brief-2026-12-11-code-paths-and-trace-points (cadcam-kg `program/briefs/`).
Measured on 2026-12-22 against the night run of 2026-12-21 (FreeCAD `weekly-2026.12.09-207-gf8df2d86f6`,
codegraph `c5c8b02`). Words as in the brief: a **trace-point** is a named point on the flow, a
**code-path** a route through branching and looping flow, a **chop** the points on some code-path between
two points.

The question the brief started from: *"The data was fine when `obj.load()` read it and is corrupt at
`obj.checkAndSave()`: which trace-points lie on any code-path between the two?"*

## In short

| Level | What it is | State | What it answers |
|---|---|---|---|
| 1 | chop over `CALLS` | done; starter query 26 | which functions lie on some call path from A to B |
| 2 | chop over basic blocks (`NEXT`, `INTO`), dominators, trace-points | done, loaded for all of FreeCAD; queries 27-29, 31 | which trace-points and calls lie between two calls; what happens on every path; what is always before or after |
| 3 | data-flow: who writes and reads a field | the writers between two points: `cg-writers-between`, query 44 (2026-12-22); `WRITES` / `READS` (query 30) | which functions on a code-path from A to B change a given field |
| 4 | trace-points that log at runtime | not begun | what actually ran, in what order, with what values |

Recommendation (the owner decides): level 3, the part that narrows a chop to writes, is worth elevating
now, as a starter query and a tool; full data-flow waits for a question. Level 4 stays a future
consideration; when it is taken up, its log is OCEL 2.0, not a format of our own.

## What is in the graph

| | FreeCAD | graphkit-core | qt-graphkit | NodeGraphQt | qt-graphkit-app |
|---|---|---|---|---|---|
| `:BasicBlock` | 515,720 (C++ 355,585, Python 160,135) | 16,581 | 8,988 | 5,659 | 3,904 |
| functions with blocks | 83,598 | 2,666 | 1,638 | 1,003 | 691 |
| trace-points | 0 | 7 | 0 | 0 | 0 |

Across them: 619,679 `NEXT` edges (fall-through 221,668; `true` / `false` 217,336; `return` 68,557;
`back` 36,571; `except` 22,251; the rest loop, raise, case, break, continue, guard, goto), 192,537 `INTO`,
163,539 `WRITES` and 333,032 `READS` (63,834 of the writes by block, Python with flow). FreeCAD's flow
covers every function under `src/`, C++ and Python, from the night run; OpenSCAD and LinuxCNC have none
(their profiles do not ask for it).

Every query below took well under a second.

## Level 1: the chop over calls

Forward over `CALLS` from A, backward from B, keep what both reach (query 26).

- **graphkit-core**, `Materials.import_file` to `versioned.write_exclusive`: 4 functions, with the calls
  between them (`import_file` -> `add` -> `write_new` -> `write_exclusive`, and `add` -> `write_exclusive`
  directly). Right, and the whole answer.
- **FreeCAD C++**, `App::Document::recompute` to `App::DocumentObject::execute`: forward reaches 1,621
  functions, backward 1,378, the chop is 4: `recompute` -> `_recomputeFeature` ->
  `DocumentObject::recompute` -> `execute`. Right for the base class, and far too small for the question.

What it cannot see:
1. **Virtual calls.** A C++ call goes to the method named, not its overriders. `DocumentObject::execute`
   has 217 overriders, all with flow. Following `OVERRIDES` as well turns `_recomputeFeature`'s 790
   reachable functions into 52,791: the question then needs to know which object it is about (the
   receiver's type), or the chop is most of FreeCAD.
2. **Python calls the loader cannot resolve:** about a tenth of FreeCAD's Python calls are `CALLS` edges
   (schema guide, known limits); calls by attribute name and framework dispatch (Qt signals, command
   registration) are not.
3. **No order.** A function in the chop may run its part before A or after B.

Level 1 is the right first filter and a cheap one; on its own it tells which functions, not where in them.

## Level 2: the chop over blocks

Blocks per function with `NEXT {kind}`, `INTO` from the block holding a call to the callee's entry, and
dominators on each block (`doms`, `pdoms`, `every_path`, `every_valid_path`, `every_exit`). Trace-points are
annotation files linked `AT` a block.

- **Trace-points between two calls** (query 27), graphkit-core `Materials.add` from `check_format` to
  `write_new`: 7 trace-points, six in `add` itself and one in a callee (`versioned.unique_id#dir-claimed`),
  each marked on every path or not (`private-gitignore`, `bytes-written` and `text-written` are on some
  paths only). This is the brief's question, answered, on code we know.
- **On every path** (query 28): which of `add`'s calls always run (`check_label`, `check_format`,
  `unique_id`, `write_new` ...) and which only on some (`ensure_gitignore`, the bytes or text write).
- **Always before, always followed by** (query 29): `check_format` is always before `unique_id` and
  always followed by it; `ensure_gitignore` is always followed by `write_new` but not always before it.
- **One of these on every valid path** (query 31), with a path that avoids them as the counterexample when
  there is one. On the dag-mutation pilot's 58 FreeCAD targets this cut agrees with Opus on 54 for
  "always", where the hand-tuned syntax walk reached 53 (`experiments/static-dag/README.md`).
- **FreeCAD C++**, inside `App::Document::recompute`, from the block that builds the dependency list to
  the block that checks `isTouched` after `_recomputeFeature`: a chop of 70 blocks, whose 29 callees run 2,533 blocks in 330
  functions. Small enough to read or to place trace-points in; the same virtual-call limit as level 1
  applies to the callees.

What it cannot see, besides level 1's limits (schema guide, known limits):
1. **Block granularity.** A trace-point in the same block as the start call counts even if it sits just
   before it.
2. **Branches inside expressions:** `&&`, `||`, `?:`, conditional expressions and comprehensions do not
   branch; C++ raises only at a `throw` statement; macros that hide control flow (`Q_ASSERT`, `PY_TRY`) are
   one statement; logging macros show up as calls (`FC_LOG` gives `Base::Console`, `LogLevel::isEnabled`
   ... in every block that logs).
3. **A and B in different functions.** Query 27 follows calls down from the chop, not up: when the two
   points are in different functions, the common callers have to be found first. The brief put that in
   Python; it is not built.
4. **No tool yet.** The chop is a starter query with example values, not a command that takes two points.

## Level 3: data-flow, begun

`WRITES {ops}` and `READS` from functions (and Python blocks) to fields and project variables, from the
night run for all of FreeCAD (query 30). They already narrow a chop to the functions that change
something: in the `recompute` chop above, `App::DocumentObject::StatusBits` is written by `touch`,
`purgeTouched`, `setStatus` and `resetError`, and most other writes are to `App::ObjectIdentifier`'s
fields. For the brief's question ("fine at `load()`, corrupt at `checkAndSave()`") that is the useful
answer: the writers of the corrupted field that lie on a code-path between the two.

What it cannot see: writes through references or pointers to a field; which object's field (every
`StatusBits` is one field); Python fields set from outside their class. The step after that is real
data-flow (reaching definitions within a function, values passed into calls), which no question has
needed yet.

**Worth elevating, in part:** a starter query and a command for "the writers of this field on a
code-path from A to B" (levels 2 and 3 together), and the common-caller step that lets A and B be in
different functions. Reaching definitions and alias analysis: not until a question needs them.

**Now there (2026-12-22, brief-2026-12-22-field-writers-between-two-points):**

- `uv run cg-writers-between A B --field F [--project P] [--depth 4]` (`codegraph_store/between.py`,
  read-only). A and B are the functions called. It finds where they meet: the functions that lead,
  through their calls, to A and to B (up to `--depth` calls above each) and have a code-path from a
  call leading to A to a call leading to B; a meeting inside one call to a lower meeting is left to
  the lower one. In each it takes the chop over blocks, follows the chop's calls down (whole
  functions), and lists the writers of the field with file and line, `ops` and the calls that lead
  there. In the meeting function only writes inside the chop count (by block). Every answer prints
  the limits above. A command, not a question in steps: the meeting is a walk upwards whose length
  is not known beforehand, and the path to each writer is kept as it goes, which a fixed list of
  queries does not do.
- FreeCAD, `getDependencyList` to `DocumentObject::execute`, field `App::DocumentObject::StatusBits`:
  the closest meeting is `App::Document::recompute` (call to A at line 2926, to B through
  `_recomputeFeature` at 2960 and 2970), chop 70 blocks, its calls run 330 functions; writers
  `setStatus` (from line 2929), `resetError` (through `_recomputeFeature`), `purgeTouched` (3001) and
  `touch` (through `enforceRecompute`). Eleven further meetings within 4 calls (`recomputeFeature`,
  `SubShapeBinder::execute`, GUI commands that recompute ...) are listed by name; `--meetings N` shows
  them. Under a second.
- graphkit-core, `Guide._close_question` to `Guide._tell`, field `Guide.state`: in `Guide._answered`,
  the assignment at line 721 lies in the chop, and `_set` (line 564) is reached through line 717.
- Starter query 44: the same for A and B called in one function, in Cypher alone.

## Level 4: trace-points that log, not begun

Trace-points with watch values that log when they fire, compared with the structural and declared
order (the research note's three layers). Checked first, as the brief asked:

- **OCEL 2.0** (object-centric event log, the specification of 2023-10-16) has events with a type and a
  time, objects with a type and attributes that change over time, event-to-object links with a qualifier,
  and object-to-object links; it is stored as JSON, XML or a relational (SQLite) file. A trace-point's
  address is an event type, its watch values are object attributes, and the object a run is about
  (a document object, a work item) is an object: it fits without a format of our own.
- **PM4Py** reads and writes OCEL 2.0 in all three formats and does object-centric discovery and
  conformance checking (Petri nets, directly-follows graphs); Ocelot, OCPA and OCπ are other tools on
  the same format. Its exact functions and versions are to be checked when the work starts.

**Not worth elevating yet.** It needs instrumented code to run (outside this brief), a real debugging
question to try it on, and for LinuxCNC the Machine link's rule (read-only, outside realtime). Levels 2
and 3 already place the trace-points such a run would need; that is where the static work stops.

## Sources

- Starter queries 26-31 in `queries/starter/`; flow and field facts in `docs/schema-guide.md`;
  `experiments/static-dag/README.md` (the cut against the pilot).
- The research note behind the brief (qt-graphkit-app `research/2026-12-11-temporal-graphs.md`, Part 2).
- OCEL 2.0 specification, arXiv 2403.01975; OCEL 2.0 resources, arXiv 2403.01982; core model and design
  space for object-centric event data, arXiv 2410.14495.
