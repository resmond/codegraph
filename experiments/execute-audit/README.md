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
`audit.py` takes about a minute and needs the checkout at the run's revision. It writes `report.md`,
`effects.jsonl` (type, kind, what, place, trust, path from `execute`) and `reactions.jsonl` (what a
type does when someone else changes one of its properties). `check.py` runs twelve of FreeCAD's test
modules with a document observer and compares (about a minute; a built FreeCAD). `provoke.py` makes
the knock-on below happen for every type; `check.py <audit dir> --provoked` compares.

## How it reads the code
- Start: the type's own `recompute` and `execute`, and its extensions' `extensionExecute`; a Python
  proxy's `execute(self, obj)`. Calls on the object itself go to the method that type really has.
- Whose member a line touches: `X` and `this->X` are the object's; `other->X` is not. In Python the
  object is the parameter after `self`, followed into the functions it is passed to.
- Setting a property calls `onChanged`: followed too, only the branches for properties written.
- **Knock-on.** A new shape renumbers faces and edges, so FreeCAD rewrites every reference to them
  (`GeoFeature::updateElementReference`), and each object holding one runs its own `onChanged` at
  once, inside the first object's recompute. What follows depends on the holder, so it is kept per
  holder type. The same is done for properties that some `execute` sets on another object.
- `sure`: the place is reached by calls on known objects, and the receiver is known. It says the
  code is there, not that it runs every time: conditions are not evaluated. `likely`: through
  `onChanged`, another object's method, a parameter, or a name.

## Results (2026-12-11, revision `bee2c38680`)
| Effect | Types | Places (`sure`) |
|---|---|---|
| Creates, deletes or copies objects, or uses transactions | 29 | 86 (82) |
| Sets a property of another object | 124 | 100 (17) |
| Touches, recomputes or un-touches another object | 29 | 45 (16) |
| Writes user preferences | 16 | 20 (20) |

Of the 124 types, 63 are PartDesign features whose `onChanged` passes their material on to the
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

## Check 1: FreeCAD's own tests
3,833 tests, 18,223 recomputes, 272 object types (271 could be matched to the audit).

| Seen | Predicted |
|---|---|
| 1,006 changes of the object's own properties (type and name) | 720 (72%) |
| 90 changes outside the object (type, the other's type, property or action) | 75 by name, 12 as "some property, by pointer", 3 not |

Of the 75: 38 are knock-ons of the changed shape, 35 are set by the recompute itself, 2 are
knock-ons of a property it set. A property of the same holders picked at random would count as a
knock-on of the shape 27% of the time. The rules were adjusted while comparing with these tests, so
this is not an independent score.

30 of the types have a `sure` outside effect; 17 were seen having one. Of the other 241 types, 19
were. The 13 not seen may need a condition the tests do not meet: this does not show them wrong.

Not predicted: `MultiTransform` setting `Spacings2` of its `LinearPattern`, and `ArchWall` setting
`Points` and `End` of the wire it is based on. A change is credited to the next object that finishes
recomputing (`observe.py`), so one made by an object recomputed inside another's `execute` can land
on the wrong one.

## Check 2: the knock-on, provoked
The rules were committed first (`ded062d`). Then `provoke.py` made an object of every type FreeCAD
can create refer to a face and to an edge of a cut solid, through each link property it has, and
moved the cutting tool. 616 tries; 140 types had a reference rewritten.

| Seen | Predicted by the committed rules | After one fix |
|---|---|---|
| 279 references rewritten (type and property) | 270 | 279 |
| 165 other properties changed at once | 159 (39 expected at random) | 159 |

- The nine references were on the seven Measure types whose base class is a template instance; the
  audit had left those types out altogether. The fix was made after seeing this, so 279 of 279 is
  not a score.
- The 165 come from few mechanisms: mostly an attached object moving (`Placement`, then `Shape`),
  and FEM constraints recalculating their points and normals.
- 210 predicted changes were not seen: the audit does not evaluate conditions, and it lists writes
  of a value that is already there (`AttacherType`, `AttacherEngine`, `_ElementMapVersion` are 154
  of them). Read a prediction as "can", not "will".
- Python proxies are not in this check; it creates C++ types only.
- **FreeCAD crash found on the way.** Recomputing a `Part::MultiCommon` with no shapes crashes
  FreeCAD: `FeaturePartCommon.cpp:152` takes `shapes.front()` of an empty list.

## Limits
- The tests run without the GUI: effects on display are not checked.
- Calls through function pointers and signals, and `setattr`, are not followed. Extensions added
  at run time are, when the class's own text adds them.
