# Plan: a structure layer (who is used, who belongs together, what goes up a layer)

Status: **agreed and built 2026-12-12** as `cg-structure` (`packages/structure`), after a trial on
FreeCAD (`experiments/structure/`). Section 5 says what was built; the owner's reading of a
module's first 50 is still open.

## 1. Intent

Facts computed from the loaded links, with no model, so that a question, a lens or an LLM job can
start from a short list instead of 3,600 files. A step after the load, like the type lift.

## 2. The trial

Unit: a source file with its header, or one Python file; tests and generated files left out.
FreeCAD `bee2c38680`: 3,590 units, 24,930 links between them, 7 seconds after the graph is built.

| Question | Result |
|---|---|
| Do clusters mean anything? Files that changed together in 3 or more commits (9,826 pairs, same module) | 49% are in one cluster, 12.5% by chance. Folders: 78%, 33% by chance (they are fewer and larger) |
| Do they add anything to folders? Only pairs in one folder (7,611) | 54% in one cluster; any two files of those folders: 32% |
| Is a cluster the same on the next run with another seed? | Mod/BIM 0.99, Part 0.94, Fem 0.92; Gui and TechDraw 0.55 (pairs kept, of 1) |
| Links up a layer (Base < App < Gui, core < module) | one: 12 files of `Material/App` include `Gui/MetaTypes.h` |
| Modules that need each other | Draft and BIM. Sketcher and TechDraw were reported too, wrongly (section 3) |

**Which files will need fixes?** Share of later fixing commits that touch the first 100 files by
each measure (measures of history stop at the cut; 2.8% is what any 100 files get):

| Measure | after 2026-06-01 | after 2025-12-01 |
|---|---|---|
| Best possible | 44.0% | 39.4% |
| Lines of code | 16.7% | 18.6% |
| Lines x commits | 15.9% | 18.7% |
| Commits before | 14.9% | 16.5% |
| Bridges (betweenness) x commits | 12.5% | 15.2% |
| Bridges | 10.6% | 12.8% |
| Number of users | 8.9% | 10.1% |
| PageRank | 6.7% | 7.0% |

So betweenness times churn, the measure first planned for hot spots, does no better than size.
What a file is *for* is a different question: the number of users answers "what does the module
rest on" readably (in Part: `TopoShape`, `PartFeature`, `PropertyTopoShape`, `Geometry`).
PageRank puts `GeometryExtensionPyImp`, used by one file, fourth: it passes on the weight of
`GeometryExtension`.

Limits: one project, one revision; the links are today's while the fixes are older, which favours
the structural measures; "fix" is read from commit subjects; files changed together is a proxy
for belonging together. Python links are fewer than the code has (calls that could not be
resolved), so Python modules look looser than they are.

## 3. What the trial found wrong in the facts

- A class that is only declared, or an alias repeated in several headers (`PyObject`), is recorded
  in the file that was parsed first. Counting those gave 599 links up a layer instead of 12; the
  ones looked at were Qt, Python and XML types credited to the wrong file. The rules skip them;
  queries over `DECLARED_IN` have to as well. A layer that only names a higher class
  (`class X;`) is therefore not reported either.
- Global classes of the same name in two libraries are one node (`docs/graph-gaps.md`).

## 4. Decisions

1. **Compute in Python after the load, not in the database.** The deployed Neo4j Community has no
   Graph Data Science plugin; adding it means a server change. One more dependency: `networkx`
   (BSD). Louvain, or Leiden later, is in it.
2. **Store per file:** number of users, users from other modules, lines, cluster id; per cluster a
   node with its module, size and five most used files as its label. Not PageRank, not bridges.
   Hot spots stay a query: lines x commits.
3. **Clusters as a hint, with their stability.** Below about 0.7 they are not shown as "parts of the
   module". Numbering changes between loads, so nothing human may refer to a cluster id.
4. **Links up a layer** as a starter query plus the rules of section 3; no new relation.
5. **Schema** changes (file properties, `Cluster`) in the same commit as the code.

Done when a module's first 50 agree with the intuition of someone who knows it: `run.py` writes the
list for one module, and the owner reads it.

## 5. What was built

- `cg-structure [--project freecad] [--dry-run]` reads the links back from Neo4j, so it needs no
  run folder, and replaces its previous values in one transaction. FreeCAD: 16 seconds; 3,590
  units on 5,133 files, 166 clusters of three units or more.
- The night run does it after FreeCAD's load, as a step of its own: if it fails, the load still
  counts. A `cg-load` by hand deletes the values; run `cg-structure` after it.
- The values belong to a unit and are repeated on each of its files (`File.unit`).
- `Cluster.stability` is measured per module, not per cluster. On `7b5a47867b` these are below
  0.7: Gui and TechDraw 0.55, CAM 0.57, Points 0.64, PartDesign and Robot 0.65, Sketcher 0.66,
  Draft 0.67.
- Only files under `src/`, which suits FreeCAD, OpenSCAD and graphkit-core; NodeGraphQt and
  LinuxCNC's Python keep code elsewhere. Only FreeCAD's results have been checked.
- Starter queries 37 (what a module rests on), 38 (files that belong together), 39 (links up a
  layer; needs no structure step) and 40 (large and often changed).
- No record changed, so the schema version stays 0.7 and nothing is extracted again for it.
