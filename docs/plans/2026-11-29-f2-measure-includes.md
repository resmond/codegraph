# F2 plan: remove unused includes from MeasureRadius.cpp and MeasureDiameter.cpp

Status: **done 2026-11-30**: reviewed and committed on the FreeCAD branch (`a90db3d59f`); run `2026-11-29-f2-measure` loaded 2026-11-30. Drafted 2026-11-29 from the graph and the include-cleaner baseline
(`~/.cache/codegraph/baseline-2026-11-29/`). First run of the supervised edit loop
(explore-and-refactor.md §4, tool-tasks.md §3 F2). This file is the intent record until the
annotations package exists.

## 1. Intent

Remove 7 unused `#include` lines from each of two files in `src/Mod/Measure/App/`.
No other change.

Expected effect on the facts:
- **INCLUDES:** 14 edges fewer. Each file goes from 11 includes to 4: `App/Application.h`,
  `App/Document.h`, `App/MeasureManager.h` and its own header.
- **Everything else unchanged** at graph level: symbols, CALLS, OVERRIDES, INHERITS, USES_TYPE.
  Each file's own lines move up by 9 (7 includes, 2 blank lines), which changes positions but
  not identities.

## 2. Evidence

| Check | Result |
|---|---|
| clang-include-cleaner 21.1.8 (baseline) | Flags exactly these 7 per file. No parse errors in either TU. |
| Text check of each file after the include block | 0 uses of `TopExp_Explorer`, `TopoDS::`, `TopoDS_Edge`, `TopoDS_Wire`, `BRepAdaptor_Curve`, `BRepLProp_CLProps`, `Part::Feature` |
| The 4 `Part::` uses per file | `Part::MeasureRadiusInfo` / `MeasureDiameterInfo`, from `Mod/Part/App/MeasureInfo.h`, which each file's own `.h` includes |
| Graph: `(:File)-[:INCLUDES]->` for MeasureRadius.cpp | 11 edges, matching the source exactly |
| Preprocessor | No `#if` / `_PreComp_` blocks around these includes |

The two files have the same include block. `MeasureDiameter.cpp` (2025) was probably copied from
`MeasureRadius.cpp` (2023): its first 37 lines differ only in the SPDX author line and the own-header name.

## 3. Edit list

Both files, same lines. Blank lines 29 and 33 also go, so that one blank line separates the
remaining groups (`App/*`, then the file's own header) as before.

| Line | Remove |
|---:|---|
| 23 | `#include <TopExp_Explorer.hxx>` |
| 24 | `#include <TopoDS.hxx>` |
| 25 | `#include <TopoDS_Edge.hxx>` |
| 26 | `#include <TopoDS_Wire.hxx>` |
| 27 | `#include <BRepAdaptor_Curve.hxx>` |
| 28 | `#include <BRepLProp_CLProps.hxx>` |
| 34 | `#include <Mod/Part/App/PartFeature.h>` |

Kept: `App/Application.h`, `App/Document.h`, `App/MeasureManager.h`, and the file's own header.

## 4. Steps

Each step has a pass condition. If a step fails, stop and log it in §6; don't work around it.

1. **Branch.** In `~/src/FreeCAD`: `git switch -c codegraph/f2-measure-includes` from `main` at
   `226841e6cd`. The branch stays local, with no push. Pass: clean tree.
2. **Apply with the tool,** not by hand:
   `scripts/fc-clang-tool.sh include-cleaner --edit --disable-insert src/Mod/Measure/App/MeasureRadius.cpp src/Mod/Measure/App/MeasureDiameter.cpp`
   The tool removes include lines only, so delete blank lines 29 and 33 by hand afterwards and
   say so in the commit message. Pass: `git diff --stat` shows 2 files and 18 deletions
   (14 includes, 4 blank lines), and the diff matches §3 line for line.
3. **Build:** `pixi run build-release`. Expected: 2 objects recompiled and `Measure.so` relinked,
   seconds. Pass: exit 0 with no warnings (`-Werror` is on).
4. **Test:**
   - `pixi run ctest --test-dir build/release -R Measure`: 39 tests. Pass: 39/39.
   - Full ctest, for comparison with the baseline. Pass: the same 2 known failures and no others
     (`QuantityOrExpressionAcceptsLocalizedUnarySigns`, `realCrashCapturesUsableFrames`).
   - No test reaches these classes, either from C++ (graph: 0 test callers) or from Python (grep).
     A clean build is the real check for an include removal; §5 lists what it can't see.
5. **Re-parse the two TUs** into a copy of the run, so the loaded run stays untouched:
   - `cp -al` the 2026-11-27 run to `runs/2026-11-29-f2-measure`.
   - Delete the two `tus/src__Mod__Measure__App__Measure{Radius,Diameter}.cpp.*.jsonl` files in
     the copy. These are hard links, so deleting them in the copy leaves the originals intact.
   - Run `uv run cg-extract-cpp --out <copy> --match Mod/Measure/App/MeasureR` and the same with
     `MeasureD` (~10 s each). File names are a hash of the path, so they come back the same.
   - Pass: both TUs have 0 errors.
6. **Compare the facts with the intent:** run `uv run cg-load --dry-run` on both runs and diff the
   counts. Pass: `n_rel_INCLUDES` is lower by exactly 14 and every other count is the same.
   Any other difference needs an explanation before going on. One possible cause: a symbol that
   only these TUs pulled in through `PartFeature.h`, which is unlikely because that header is
   widely included.
7. **Review:** you read the diff, the build and test results and the count comparison.
8. **Commit** on the branch, if you approve, with a message naming the tool, its version and this
   plan. Then either load the new run (`cg-load --run <copy>`) or keep the 2026-11-27 run loaded.
   Upstreaming to FreeCAD is a separate decision.

Estimated time: about 15 minutes of machine time, mostly the dry-run loads and the full ctest.

## 5. What this plan can't check

- **Other build configurations:** Windows/macOS, other OpenCASCADE versions, and PCH builds. The
  removed headers supply nothing the files use, so they shouldn't matter there either, but only
  this Linux build is actually run.
- **Behaviour:** no test exercises `MeasureRadius` / `MeasureDiameter`. An include removal can't
  change behaviour unless it changes which overload or template specialisation gets chosen. That
  can't happen here because the files use nothing those headers declare.

## 6. Log

Each step's result, anything that surprised us, and gaps (copied to `docs/graph-gaps.md`).

- Gap found while drafting: a first query used `qualified_name`; the property is `qname`
  (checklist step C2).

### Run of 2026-11-29

| Step | Result |
|---|---|
| 1 Branch | `codegraph/f2-measure-includes` from `226841e6cd`, clean tree. Pass. |
| 2 Apply | include-cleaner removed exactly the 7 includes per file; blank lines 23 and 27 (formerly 29 and 33) deleted by hand after checking they were blank. 2 files, 18 deletions. Pass. |
| 3 Build | rc 0, 0 warnings. Exactly 2 objects compiled (`MeasureRadius.cpp.o`, `MeasureDiameter.cpp.o`). The other 86 steps were relinks caused by FreeCAD's `version_file`, which embeds git state, because the branch changed. Pass. |
| 4 Test | Measure 39/39. Full ctest 2,224/2,226 in 105 s, the same 2 known failures as the baseline. Pass. |
| 5 Re-parse | Run copy `runs/2026-11-29-f2-measure`; both TUs 0 errors, 24 s each. Pass. |
| 6 Compare | Every count the same except `INCLUDES` 33,319 → 33,307 (−12, not −14). The edge sets show the 14 planned edges gone and 2 new ones: `MeasureRadius.h → App/GeoFeature.h` and `MeasureDiameter.h → App/GeoFeature.h`. Both are real `#include` lines that the graph was missing (gap 3 below). **Pass, with the difference explained.** |
| 7 Review | Approved 2026-11-30. |
| 8 Commit | `a90db3d59f` on `codegraph/f2-measure-includes` (local, not pushed). Run `2026-11-29-f2-measure` loaded 2026-11-30 (1.1 min): `INCLUDES` 33,307, each file 4 includes as intended. Its `freecad_rev` still says `226841e6cd` (gap 4). |

Deviations from the plan:
- Step 4: the first full ctest ran without a throwaway `FREECAD_USER_HOME` and was about 60 times slower, because every test process loaded the real profile and its addons. I stopped it after 10 minutes and confirmed that no file in the real profile had changed. The rerun used a throwaway profile, as the baseline did.
- Step 5: `cp -al` was applied to `tus/` only. The run's log and metadata files were copied for real, because the extractor appends to them and appending through a hard link would change the original run too.

Gaps:
1. `qualified_name` vs `qname` (above).
2. **Per-TU fact files are not self-contained.** A worker emits each header's facts only the
   first time it walks that header (`extract.py`, `done_headers` / `seen_syms`), and the loader
   merges across workers. Re-parsing one TU in a fresh worker gave 7–16 times more records, and
   dropped 66 header-to-header include edges from that file that it had emitted first in the
   old run. Swapping TU files is only a valid delta when checked at whole-graph level, as step 6
   did. An incremental re-parse (schema item E) needs to handle this.
3. **INCLUDES misses includes of headers that are already included.** `tu.get_includes()`
   (libclang `clang_getInclusions`) lists headers actually entered, so a guarded header that is
   already included gets no edge, and which file "owns" an edge depends on include order.
   Fix: record `INCLUSION_DIRECTIVE` cursors (parse with the detailed preprocessing record),
   which capture every `#include` line. This affects include fan-in (query 14) and any include
   cleanup planned from the graph.
4. **A re-parsed run copy keeps the old `freecad_rev`.** The run metadata is copied, not
   regenerated, so the loaded run says `226841e6cd` although its two Measure TUs come from
   `a90db3d59f`. An incremental re-parse (schema item E) should record the revision per TU, or
   at least mark the run as mixed.
