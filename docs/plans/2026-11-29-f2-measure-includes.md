# F2 plan: remove unused includes from MeasureRadius.cpp and MeasureDiameter.cpp

Status: **draft, not started**. Drafted 2026-11-29 from the graph and the include-cleaner baseline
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

Fill in while running: each step's result, anything that surprised us, and gaps for
`docs/graph-gaps.md`.

- Gap found while drafting: a first query used `qualified_name`; the property is `qname`
  (checklist step C2).
