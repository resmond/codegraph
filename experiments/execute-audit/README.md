# What does execute() change besides its result?

FreeCAD recomputes an object by calling its `execute()`. The dependency graph assumes that the
call changes that object's outputs and nothing else. Changes elsewhere cost extra: another object
touched during a recompute makes `Document::recompute` run a second pass ("still touched after
recompute"), and an object created, deleted or edited there is an edit the user did not make.

This audit lists, for every object type in C++ and Python, what a recompute can change, from the
extracted facts and the source at each place. No model and no database.

```bash
uv run python experiments/execute-audit/audit.py ~/.cache/codegraph/runs/<date>-freecad-<rev>
uv run python experiments/execute-audit/check.py ~/.cache/codegraph/reports/execute-audit-<run>
```
`audit.py` takes seconds and needs the checkout at the run's revision. It writes `report.md` and
`effects.jsonl` (type, kind, what, place, trust, path from `execute`). `check.py` runs twelve of
FreeCAD's test modules with a document observer and compares (about a minute; a built FreeCAD).

## How it reads the code
- Start: the type's own `recompute` and `execute`, and its extensions' `extensionExecute`; a Python
  proxy's `execute(self, obj)`. Calls on the object itself go to the method that type really has.
- Whose member a line touches: `X` and `this->X` are the object's; `other->X` is not. In Python the
  object is the parameter after `self`, followed into the functions it is passed to.
- Setting a property calls `onChanged`: followed too, only the branches for properties written.
- `sure`: the place is reached by calls on known objects, and the receiver is known. It says the
  code is there, not that it runs every time: conditions are not evaluated. `likely`: through
  `onChanged`, another object's method, a parameter, or a name.

## Results (2026-12-11, revision `bee2c38680`, 312 C++ and 239 Python types)
| Effect | Types | Places (`sure`) |
|---|---|---|
| Creates, deletes or copies objects, or uses transactions | 24 | 86 (82) |
| Sets a property of another object | 118 | 86 (15) |
| Touches, recomputes or un-touches another object | 29 | 45 (16) |
| Writes user preferences | 16 | 20 (20) |

Of the 118 types, 63 are PartDesign features whose `onChanged` passes their material on to the
Body, and 26 are CAM operations that update their Job's `CycleTime`.

Read in the source and confirmed:
- **A preference left changed (bug).** `AreaCalculator` (BIM, `ArchComponent.py:1523`) switches on
  TechDraw's `allowCrazyEdge`, and two early `return`s (a face that cannot be projected) skip the
  lines that restore it. 13 BIM types run it on every recompute. Draft's hatch
  (`hatch.py:191`) does the same without `try/finally`, so an exception leaves it on.
  `ArchTessellation.py:850` has the safe version.
- **Import into the live document.** `ArchReference` (`ArchReference.py:209`) imports a DXF into the
  document being recomputed and deletes the new objects afterwards. The eight preferences it sets
  are in a group of its own, so they do no harm.
- **Debugging left in.** `ArchPanel` stores wires on the `FreeCAD` module (`ArchPanel.py:485`,
  marked `# REMOVE`).
- **Unreachable self-deletion.** CAM's 3D Surface opens a transaction and deletes itself if
  `cancelOperation` is set (`Surface.py:1026`); nothing in `src/Mod/CAM` sets it.
- **By design, but outside the result:** links with copy-on-change, `SubShapeBinder`, `AssemblyLink`
  and `AssemblyObject` create and delete objects; `AssemblyObject` swaps a joint's limits when they are the wrong
  way round; `MultiTransform` places its sub-features and calls `purgeTouched` to avoid the second
  pass; a Transformed feature without a base reroutes the next feature's `BaseFeature`;
  `ArchMaterial` colours the objects that use it.

## Check against real recomputes
3,833 tests, 18,223 recomputes, 272 object types (271 could be matched to the audit).

| Seen | Predicted |
|---|---|
| 1,006 changes of the object's own properties (type and name) | 712 (71%) |
| 72 changes outside the object (type and property or action) | 31 exactly; 7 as "some property, by pointer"; 34 not |

29 of the types have a `sure` outside effect; 16 were seen having one. Of the other 242 types, 20
were. The 13 not seen may need a condition the tests do not meet: this does not show them wrong.

The 34 not predicted, by reading rather than by proof:
- Most follow from one mechanism: a new shape makes FreeCAD rewrite the references other objects
  hold to it (`GeoFeature::updateElementReference`, reported as `link-update`), and those objects
  then react in their own `onChanged` (a sketch moves, a FEM constraint recalculates its points).
  The audit reports the first step and does not follow the second.
- Draft's `Array` gets its link extension at run time (`addExtension`), so its class does not
  show it.
- `ArchStairs` sets `Base` on its railing: in the code and seen, but skipped, since the variable's
  origin is unknown and `Base` is also an attribute of plain geometry.
- Some belong to another object: one recomputed from inside another's `execute` is credited with
  the outer one's earlier changes (`observe.py`).

## Limits
- The tests run without the GUI: effects on display are not checked.
- Types that FreeCAD extends at run time, calls through function pointers and signals, and
  `setattr` are not followed.
- The rules were adjusted while comparing with these same tests, so the numbers above describe
  this revision and this suite; they are not an independent score.
