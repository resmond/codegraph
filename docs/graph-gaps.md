# Graph gaps

Running log of questions the graph failed to answer, or answered wrongly (tool-tasks.md §3, §4).
These entries, not the to-do list, decide what the schema does next (section E).

## 2026-11-29 Which tests reach MeasureRadius? (first query attempt)
- Asked: Claude, while planning F2, filtering on `s.qualified_name`
- Graph answer: none (empty result, no error)
- Missing or misleading fact: the property is `qname`. Neo4j silently returns nothing for an unknown property.
- Would be fixed by: naming aligned with Kythe or SCIP, or a short schema guide Claude is told to read (C4)

## 2026-11-29 What does re-parsing two TUs change? (F2 step 6)
- Asked: compare the facts before and after removing includes from two TUs
- Graph answer: partial. Each TU's fact file changed far more than the edit did.
- Missing or misleading fact: per-TU files hold header facts only when their worker walked the header first (`done_headers` / `seen_syms` in extract.py), so they are not self-contained
- Would be fixed by: incremental re-parse of affected TUs, plus a graph diff (section E)

## 2026-11-29 Which files include App/GeoFeature.h? (F2 step 6)
- Asked: the INCLUDES delta after the F2 edit (expected −14, got −12)
- Graph answer: wrong. `MeasureRadius.h → GeoFeature.h` and `MeasureDiameter.h → GeoFeature.h` were missing before the edit.
- Missing or misleading fact: INCLUDES comes from `tu.get_includes()`, which lists only headers actually entered, so a guarded header that is already included gets no edge
- Would be fixed by: new: record `INCLUSION_DIRECTIVE` cursors (detailed preprocessing record) for every `#include` line
- **Fixed in the extractor, schema 0.3 (2026-11-30):** edges come from `INCLUSION_DIRECTIVE` cursors, with the line. Checked on the Measure module (37 TUs): every old edge kept, 1,042 distinct edges added, all 1,890 (src, dst, line) records match an `#include` line in the source. In the graph since run `2026-11-30b-freecad-226841e6cd`: INCLUDES 33,307 → 41,844.

## 2026-11-30 Which FreeCAD revision is loaded? (F2 step 8)
- Asked: which revision the loaded run reflects
- Graph answer: wrong. The `:Run` node says `226841e6cd`, but the two Measure TUs were re-parsed at `a90db3d59f`
- Missing or misleading fact: a re-parsed run copy reuses the original run's metadata, including `freecad_rev`
- Would be fixed by: recording the revision per TU, or marking a run as mixed, in the incremental re-parse (section E)

## 2026-11-30 How many files include src/Gui/Action.h? (full parse at schema 0.3)
- Asked: include fan-in after the INCLUDES fix
- Graph answer: split. Some files appeared twice, once under a path like `build/release/src/Gui/FreeCADGui_autogen/include/../../../../../../src/Gui/Action.h`
- Missing or misleading fact: paths were not normalised. The moc files that Gui `.cpp` files include reach their header through `../`; 33 symbol files and 39 include targets in the 2026-11-27 run, 429 include targets once every `#include` line was recorded
- **Fixed in the extractor (2026-11-30):** `Toolchain.rel` and `is_project_file` normalise paths. Side effect: external paths lose `bin/../` (`.pixi/envs/default/include/...`). In the graph since run `2026-11-30b-freecad-226841e6cd` (loaded 2026-11-30): 0 File paths with `/../`; File 15,065 → 14,637, INCLUDES 41,990 → 41,844 as the split nodes merged


## 2026-12-07 Who calls importCSG.checkObjShape and fuse? (FreeCAD #31390, plan step 2)
- Asked: Claude, in a FreeCAD worktree session, for the callers of two Python functions in `src/Mod/OpenSCAD/importCSG.py`
- Graph answer: none. `:PyFunc` has only `CONTAINS` in and out (checked on both Python projects: 23,687 `freecad` and 1,003 `nodegraphqt` functions); `CALLS` exists only between C++ `:Function`/`:Symbol` nodes
- Missing or misleading fact: Python call edges. The extractor (`extract-py`) records modules, classes, functions and imports, but never visits `ast.Call`
- Would be fixed by: new: Python `CALLS` from `ast.Call`, resolved in tiers (same module, imported name, `self.` method in the class, unresolved attribute by name) with the tier on the edge; later a type-aware indexer (e.g. scip-python) for attribute calls. Answered this time by `grep -n`
- *Fixed 2026-12-11 (schema 0.5, codegraph step 3 of the boundaries plan):* Python `CALLS` with `tier`. On bee2c38680 the callers of `checkObjShape` match `grep`: 9 sites in 6 functions (`p_group_action1`, `p_offset_action`, `fuse`, `p_difference_action`, `p_intersection_action`, `p_linear_extrude_with_transform`). Starter query 21

## 2026-12-07 Which PLY actions does the importCSG parser call? (same session)
- Asked: what calls the `p_*_action` functions
- Graph answer: none, and a Python call graph would not help: PLY's `yacc` dispatches to them by the grammar rule in each docstring
- Missing or misleading fact: framework dispatch (PLY grammar rules, also Qt signal/slot connections, FreeCAD command registration by name)
- Would be fixed by: new: a "dispatched by" edge from a framework entry point to the handler, with the rule text; low priority, but list such modules so a missing caller is not read as dead code

## 2026-12-07 Which importCSG actions create a Part::MultiFuse / Part::Cut? (same session)
- Asked: which functions build a feature with `doc.addObject('Part::X', ...)` and do not compute its shape
- Graph answer: partial. The types and their properties are there (`Part::MultiFuse` and `Part::MultiCommon` have `Shapes`, no `Base`/`Tool`), but nothing links a Python function to the types it creates
- Missing or misleading fact: `addObject('<type>')` calls with a literal type name, from Python (and C++ `addObject<T>`)
- Would be fixed by: new: `(:PyFunc)-[:CREATES_OBJECT {line}]->(:DocumentObjectType)` from literal type names, in the type scan (`cg-scan-types`), which already reads Python `addProperty` calls
- **Fixed in the type scan (2026-12-12), in the graph from the next FreeCAD load:** `CREATES` from the function to the type, for names written out (`docs/schema-guide.md`); starter query 43

## 2026-12-07 Which Python tests cover importCSG? (same session)
- Asked: which tests exercise the importer
- Graph answer: none. Python test files are `:File {test: true}` but test functions have no edges to what they call (tool-tasks B4)
- Missing or misleading fact: Python CALLS (first entry); then tests-for-function works for Python as it does for C++
- Would be fixed by: the Python CALLS edges, plus `test` on `:PyFunc`
- *Partly fixed 2026-12-11 (schema 0.5):* Python `CALLS` and `test` on `:PyFunc` / `:PyClass` (the Python test rule now also counts `OpenSCADTest/`, `CAMTests/`, `test_*.py`). Three test functions call `importCSG.open` (starter query 22), but nothing below it is reached: the grammar actions run by PLY dispatch (the entry above)

## 2026-12-07 Who changed checkObjShape recently? (same session)
- Asked: the recent history of one function
- Graph answer: partial: `CO_CHANGED` and churn are per file and carry no dates
- Missing or misleading fact: commits as nodes, with dates and the line ranges they touched
- Would be fixed by: the planned `Commit` node, linked to the functions whose line ranges a commit touched

## 2026-12-11 Which `.comp` file does a LinuxCNC component's code come from? (LinuxCNC profile)
- Asked: while adding LinuxCNC (cadcam-kg brief `2026-12-10-codegraph-linuxcnc-profile`, step 4)
- Graph answer: partial. Symbols of HAL components sit in `src/objects/hal/components/<name>.c`, the C that `halcompile` writes; their source of truth is `src/hal/components/<name>.comp`, which git history (churn, authors) covers but the C facts do not point at
- Missing or misleading fact: a link from generated C to its `.comp`; `halcompile` emits `#line` directives, so libclang locations may already name the `.comp` for code from its function section (*verify* on the first loaded run)
- Would be fixed by: a `GENERATED_FROM` edge (file -> file) from a per-project rule (`src/objects/hal/components/X.c` -> `src/hal/components/X.comp`), or by keeping `#line` locations

## 2026-12-11 Which trace-points lie between obj.load() and obj.checkAndSave()?
- Asked: the owner, in a conversation on temporal graphs (qt-graphkit-app `research/2026-12-11-temporal-graphs.md`)
- Graph answer: only coarse. `CALLS` links functions (with `sites`), but there is no order inside a function: no statements or blocks, branches, loops, or call-site-to-return-site links
- Missing or misleading fact: a control-flow layer (points, `NEXT`, `OVER`, `INTO`) and trace-points attached to it; for data corruption also per-field writes and reads (the same gap `experiments/static-dag` lists for C++ member assignments)
- Would be fixed by: brief-2026-12-11-code-paths-and-trace-points (cadcam-kg `program/briefs/`)
- *Partly fixed 2026-12-11 (schema 0.6), Python only:* `:BasicBlock` with `NEXT {kind}` and `INTO`, loaded for graphkit-core; `NEXT` from the block holding a call already steps over it, so no separate `OVER` edge. Trace-points are annotations (`annotations/trace-points/`) linked `AT` a block. Starter queries 26-29: chop over `CALLS`, trace-points between two calls (chop over `NEXT`, then closure over `INTO`), calls on every path, always before / always followed by. C++ flow: schema 0.7, behind the profile's `[flow] cpp_paths` (measured on FreeCAD `src/App`; query 31). Per-field writes and reads: schema 0.7 (`WRITES`, `READS`; Python by block with flow)

## 2026-12-11 Which Python tests create a Part::Box?
- Asked: while building `cg-tests-for`: a recompute runs `execute` of the types a test created
- Graph answer: C++ only (`USES_TYPE` from the test to the class). In Python, `addObject("Part::Box", ...)` is recorded as a call with a literal argument (`_value_`), not which literal
- Missing or misleading fact: the type name a Python or C++ call creates, linked to its `DocumentObjectType`
- Would be fixed by: the extractor keeping string literals of `addObject` / `newObject` calls, and a `CREATES` link (or `fc-type` endpoints) from the boundary lift
- **Fixed in the type scan (2026-12-12), in the graph from the next FreeCAD load:** `CREATES` from the function to the type, for names written out (`docs/schema-guide.md`); `cg-tests-for` does not follow it yet

## 2026-12-11 When did this call edge appear?
- Asked: the owner, same conversation
- Graph answer: none. A load replaces a project's facts; history is per file only (`cg-extract-git`)
- Missing or misleading fact: facts with the commits they hold for; `Commit` nodes (planned)
- Would be fixed by: brief-2026-12-11-revision-time (`docs/briefs/`)
- *Fixed 2026-12-12 for what came after 2026-12-01:* `since` on live facts, and `cg-when` for older ones (by blame, marked as such) and for what went. `Commit` nodes stay planned: the ledger and git hold the commits

## 2026-12-11 What did an extractor change alter? (two runs of one revision)
- Asked: while checking the initializer-list fix: the graphs of bee2c38680 before and after it
- Graph answer: partly noise. Two runs of the same revision with the same extraction rules differ in about 80 of 136,000 symbols (7 gone, 5 new, 68 changed: `def`, `cc`, `lines`, `sig`) and in a few tens of CALLS / READS / WRITES / REFERENCES / USES_TYPE links
- Missing or misleading fact: compiler-generated members (defaulted constructors, destructors and assignments) and static members of class templates exist only in the files that use them, and a worker walks a header once, for whichever file it parses first (the 2026-11-29 entry above)
- Would be fixed by: walking a header again when a file needs a member the first walk did not have; until then, compare two runs against this much noise

## 2026-12-11 Which object types can refer to a face? (execute() audit, knock-on check)
- Asked: every FreeCAD type with a link to a face or an edge, compared with the types FreeCAD can create
- Graph answer: incomplete. `MeasureAngle`, `MeasureArea`, `MeasureDiameter`, `MeasureDistance`, `MeasureLength`, `MeasurePosition` and `MeasureRadius` (namespace `Measure`) are `Class` nodes but have no `DocumentObjectType`
- Missing or misleading fact: they derive from `MeasureBaseExtendable<...>`, and clang records each instance of that template as a class of its own with no bases, so the chain to `App::DocumentObject` stops there. The type lift bridges to the template only when the instance is not in the graph
- Would be fixed by: in `cg-lift-types`, going on at the class template when an instance has no bases (as `cpp_effects.py` in `experiments/execute-audit/` now does)
- **Fixed in the type lift (2026-12-11), in the graph from the next load:** compared on the loaded graph without writing: 7 types added (314 -> 321 from the lift), each deriving from `Measure::MeasureBase`, with 21 properties; nothing removed or changed

## 2026-12-11 Which modules need each other? (structure trial)
- Asked: cycles between FreeCAD's modules, from the links between their files
- Graph answer: wrong for Sketcher and TechDraw. `Sketcher/Gui/CommandConstraints.cpp` seems to read a field in `TechDraw/Gui/CommandCreateDims.cpp`
- Missing or misleading fact: both files define a class `GeomSelectionSizes` at global scope. clang gives both the same USR, so they are one node, filed where it was parsed first. `DependencyList`, `Vertex` and `Edge` (`App/private/DocumentP.h`, `Spreadsheet/App/Sheet.cpp`) are the same case
- Would be fixed by: in the extractor, making the USR of a global symbol defined in two `.cpp` files distinct per file; until then, distrust a link between modules that rests on one global name

## 2026-12-12 Which object types does Part define? (first run of the question set)
- Asked: while checking `questions/` against the source
- Graph answer: wrong. 25 unit test classes are `DocumentObjectType` nodes (e.g. `Mod.Test.TestDocument.DocumentBasicCases`), so counts of object types are too high
- Missing or misleading fact: `cg-scan-types` took every Python class that calls `addProperty` for a feature, and test cases call it on the objects they make. Types that only tests define (`Part::PreviewTestFeature`, in `tests/`) are real but not marked
- Would be fixed by: leaving test cases out of the scan; a `test` property on the type nodes
- **Test cases fixed in the scan (2026-12-12), in the graph from the next load**

## 2026-12-12 Which TechDraw classes does Sketcher use? (first run of the question set)
- Asked: the module cycle of the 2026-12-11 structure trial, as a question
- Graph answer: wrong, for a second reason besides the shared USR: `QFont`, `QPainter` and `QContextMenuEvent` are project classes filed under TechDraw headers
- Missing or misleading fact: a Qt class that a project header only declares (`class QFont;`) becomes a project `Class` at that line instead of an `:External`, and every user of it links there
- Would be fixed by: in the extractor, recording a class with only declarations in the project, and its definition outside, as external

## 2026-12-12 Who includes Gui/Action.h? (first run of the question set)
- Asked: the include fan-in of 2026-11-30, against the source
- Graph answer: 52 of 53. `src/Gui/3Dconnexion/navlib/NavlibCmds.cpp` is missing
- Missing or misleading fact: files this machine's build does not compile (Windows and macOS code) have no facts, and nothing in the graph says which files those are
- Would be fixed by: a `:File` node for every source file in the checkout, marked as not parsed

## 2026-12-12 Which C++ fields are behind linuxcnc.stat? (first LinuxCNC load)
- Asked: why the boundary lift could not place 66 links
- Graph answer: none of 66. `EMC_TRAJ_STAT`, `EMC_TASK_STAT` and the other status structs were not in the graph
- Missing or misleading fact: LinuxCNC compiles in `src/` with `-I../include -I.`, and libclang names a header by the include directory it was found in: `../include/nml_intf/emc_nml.hh`, `emc/nml_intf/canon.hh`. Such a path is not under the checkout, so the header's declarations were dropped and its includes pointed at a second `File`
- **Fixed in the extractor (2026-12-12), in the graph from the next LinuxCNC load:** include paths in the compile commands are made absolute. FreeCAD and OpenSCAD (CMake, absolute paths) are unaffected. A run folder made by other extractor code is now redone instead of resumed

## 2026-12-12 Who calls a C++ function template? (questions for `experiments/text-to-cypher`)
- Asked: which lines call OpenSCAD's `generate_circle`
- Graph answer: none, though there are three. None of the 1,747 function templates of FreeCAD, OpenSCAD and LinuxCNC has a caller
- Missing or misleading fact: a call to a template goes to an `:External` stub for the instance (`App::Document::addObject<App::Link>`, by its USR; the stub's `name` is the template's `qname`), with no link from the instance to the template. The stub also makes the project's own code look like a library's
- Would be fixed by: in the extractor, pointing the call at the template the instance was made from (`clang_getSpecializedCursorTemplate`), with the instance kept on the edge. Until then: match `:External` by `name`

## 2026-12-13 Which code reads an INI setting? (`experiments/doc-claims`)
- Asked: who reads `[JOINT_n]OUTPUT_OFFSET`, and each of the 204 settings in LinuxCNC's INI guide
- Graph answer: none. It knows the functions that call `findRealV` and the like, not the setting named
- Missing or misleading fact: the text given as an argument, and reads that are no call (`::TRAJ(HOME)` in Tcl, `[JOINT_0]OUTPUT_SCALE` in HAL files, which are not parsed)
- Would be fixed by: a `:Setting {section, key}` node with `READS_SETTING {default, sites}` from the function, lifted from the source text after a load, as the boundaries are

## 2026-12-15 What could the parse behind a CALLS link not see? (lineage, read from the graph)
- Asked: the limits of the run behind a FreeCAD `CALLS` link, from the lineage the `lineage` step loads
- Graph answer: partly. The run's `BUILT_WITH` options give the build type (`#ifndef NDEBUG` not parsed) and the BUILD_* modules left off
- Missing or misleading fact: the project profile's skipped translation units (`cpp.skip_tu`, `cpp.skip_tu_names`: 3rdParty, qrc and moc units) are not in the lineage, so a reading from the graph alone loses that limit
- **Fixed in the lineage (2026-12-15), in the graph from the next night run:** the profile's skips (`cpp.skip_tu`, `cpp.skip_tu_names`, `cpp.exclude`, `python.exclude`) are `:BuildOption` nodes of the run, `producer` the project's profile

## 2026-12-15 Which limits apply to a C++ CALLS link? (lineage, read from the graph)
- Asked: the limits of the parse behind a FreeCAD `CALLS` link (layer-shapes draft, jump 6)
- Graph answer: every limit of the run, including `python.exclude`, which has no bearing on C++ calls
- Missing or misleading fact: a `:BuildOption` hangs off the `:Run` only; nothing says which tool or kind of fact it limits
- **Fixed in the lineage (2026-12-15), in the graph from the next night run:** `(:BuildOption)-[:LIMITS]->(:ParseTool)`, from each tool's `stream_keys` (configure options: the tools that read `cpp.build`)

## 2026-12-21 What creates a PartDesign::Pad outside the tests?
- Asked: what a change to `PartDesign::Pad::execute` affects (question for the in-memory engine)
- Graph answer: nothing; `CREATES` gives 78 tests and no other function
- Missing or misleading fact: the Pad command does create one. `prepareProfileBased` (`src/Mod/PartDesign/Gui/Command.cpp`) builds `newObject('PartDesign::<which>', ...)` from a variable; its callers pass `"Pad"` and `"Pocket"` as literals
- Would be fixed by: following a literal argument one call down into a type name built from that parameter, marked as less certain than a name written out

## 2026-12-21 When did the files of FreeCAD's Gui module last change? (question in steps `hangs-together`)
- Asked: the `history` step of `hangs-together` for `module=Gui`
- Graph answer: the query failed; once made null-safe, no date for some files
- Missing or misleading fact: 3,195 FreeCAD `:File` nodes have no `commits` and no `last`. Every file under `tests/` (the git pass reads only `[git] paths = ["src"]`), generated and vendored files (`.pixi/`, `build/`, `3rdParty/`, which is right), and files under `src/` whose suffix is not in `[git] suffixes`: `.c` (`SelectionFilter.tab.c`, which bison writes from a checked-in `.y`), `.inl`, and extensionless headers (`src/Gui/QSint/include/QSint`)
- Would be fixed by: `tests` in the FreeCAD profile's `[git] paths`, and `.inl` plus files with no suffix in `[git] suffixes` (a profile change: the next git pass re-reads history; `rules` comparability to check first)

## 2026-12-22 Who calls emcTaskAbort? (cadcam-kg brief 2026-12-10-codegraph-linuxcnc-profile, step 7)
- Asked: the callers of LinuxCNC's `emcTaskAbort`, with their lines (linuxcnc 19dafec504)
- Graph answer: seven callers, 13 call sites, all of which the source has. One caller is `main`, filed at `src/emc/motion_planning/kinslimits.cc:102` while its call sites are in `src/emc/task/emctaskmain.cc`
- Missing or misleading fact: LinuxCNC's programs each define a global `main`, which clang gives one USR (`c:@F@main#`), so they are one `:Function` node, filed where it was parsed first; its `CALLS` are the union of every program's `main`. The same case as the `GeomSelectionSizes` classes (2026-12-11 above), here for functions
- Would be fixed by: a USR qualified by the link target (program or library) for symbols with external linkage that several targets define (`main` first); needs the build targets of `docs/boundaries.md` step 3. Until then: read `sites`, not `file`, for `main`

## 2026-12-22 Which Python screens call linuxcnc's command.abort, and what runs for it? (same brief, step 7)
- Asked: the Python that calls `command.abort`, and the C/C++ behind it down to the task's `emcTaskAbort`
- Graph answer: 19 calls (all `trust: pattern`; one endpoint has the name, five project Python methods too) from qtvcp, gladevcp, axis, gmoccapy, gscreen, touchy and pyui, all real; the C side `emcabort` (`emcmodule.cc:2026`), which writes an NML message (`NML::write`). The chain stops there
- Missing or misleading fact: (1) the NML message `EMC_TASK_ABORT` is not linked from the writer to the task's handler (`emcTaskIssueCommand`, case `EMC_TASK_ABORT_TYPE`), so nothing reaches `emcTaskAbort` across the process; (2) four calls in `share/gscreen/skins/silverdragon/silverdragon_handler.py` are missing: the profile's `[python] paths` take `share/qtvcp` but not `share/gscreen`
- Would be fixed by: (1) the NML-message boundary (`docs/boundaries.md`, later boundaries): the message type as an `:Endpoint`, written where a message of that type is constructed and sent, handled at its `case ..._TYPE:` label; (2) `share/gscreen/*.py` in the LinuxCNC profile's `[python] paths` (a profile change)

## 2026-12-22 Which files under src/emc/task changed most in the last two years, and by whom? (same brief, step 7)
- Asked: the most-changed files under LinuxCNC's `src/emc/task` in the two years before 19dafec504 (2026-12-14), with their authors
- Graph answer: only counts over the whole history: `emctaskmain.cc` 406 commits, `emccanon.cc` 370, `taskintf.cc` 251, `emctask.cc` 158, `taskclass.cc` 89; `top_authors` Haberler, Joni, Radek and others from 2004 on
- Missing or misleading fact: `:File` keeps `commits`, `authors` and `top_authors` for all history, with no window. For two years, git gives `emctaskmain.cc` 58, `emccanon.cc` 45, `taskclass.cc` 34, `taskintf.cc` 33, `emctask.cc` 20, and the main authors are Luca Toniolo, Rene Hopf and Bertho Stultiens, none of them in the graph's `top_authors`. `since_day` is recorded for FreeCAD and OpenSCAD only, from 2026-12-01
- Would be fixed by: per-file commit counts by year (or a list of commit dates and authors) from the git pass, so a window can be counted in Cypher; or `:Commit` nodes. Until then: `git log --since` on the checkout
