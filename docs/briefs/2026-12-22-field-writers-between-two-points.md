---
id: brief-2026-12-22-field-writers-between-two-points
kind: brief
track: T2
status: done
closed_by: codegraph@fe0d09a
read_first:
  - docs/code-paths.md
  - docs/schema-guide.md
  - queries/README.md
  - questions/README.md
---
# Brief: the writers of a field between two points (code-paths level 3, the part worth elevating)

**Acting repository:** codegraph. Follows the code-paths write-up (`docs/code-paths.md`, f8e9c3d), whose
recommendation the owner accepted on 2026-12-22: level 3's part that narrows a chop to writes is elevated now;
full data-flow (reaching definitions, values into calls, aliases) waits for a question that needs it; level 4
(trace-points that log) stays later.

## The question it answers
"The data was fine at A (`obj.load()`) and is corrupt at B (`obj.checkAndSave()`): which functions on a code-path
from A to B write the field?" Levels 2 and 3 together: the chop over blocks (queries 27-29, 31), narrowed by
`WRITES {ops}` / `READS` (query 30).

## The task
1. **A and B in different functions** (the write-up's limit 3): find their common callers first, then chop
   within each from the call leading to A to the call leading to B, following calls down. Python, in the store
   package, not Cypher alone if a walk is clearer that way; no UI toolkit.
2. **A starter query** for the case where A and B are in one function, with example values on FreeCAD (the
   write-up's `recompute` and `StatusBits` case is a fair one), checked against the graph.
3. **A command that takes two points and a field** (or a question in steps, if that form fits better: say which
   and why), returning the writers with file and line, the path each lies on, and the write's `ops`.
4. Its limits stated where it answers, from the write-up: writes through references or pointers are not seen;
   every object's field is one field; Python fields set from outside their class; block granularity.
5. Tests on a small fixture, and one live check on FreeCAD; the schema guide and `docs/code-paths.md` say what
   is now there.

## Done when
- The command answers the write-up's example on FreeCAD, with its limits shown, and the tests pass.
- The commit names this brief; the closing commit is reported to the owner (cadcam-kg is edited only from the
  hub session).

## Not in this brief
Reaching definitions, alias analysis, values passed into calls; trace-points that log (level 4, OCEL 2.0 when
taken up).
