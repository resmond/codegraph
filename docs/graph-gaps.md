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

