# Refactor-proposer pilot: `missing-override` on Mod/Surface

> 2026-11-30, FreeCAD `226841e6cd`, codegraph run `2026-11-30b`. Tools: codegraph
> `cg-propose` (packages/proposer) and `cg-annotations` (packages/annotations), commit 7b42850.
> Choices made for the pilot: subsystem Mod/Surface, proposal kind missing-override,
> proposals stored as annotation files (codegraph decision 2).

## What was built

| Piece | Role |
|---|---|
| Annotation files | `codegraph/annotations/proposals/<id>.yaml`, one per proposal, keyed by USR, with the last-seen anchor (file, line, snippet hash), rationale, suggested change, evidence query and `status` / `reviewer` / `review_note` |
| `cg-propose missing-override --module Mod/X` | Drafts proposals from graph evidence (`OVERRIDES`, every known location of the method) plus source text at the run's revision. Never edits FreeCAD; never overwrites a proposal a human has touched |
| `cg-annotations load` / `cg-load --annotations` | Overlays the files as `:Annotation:RefactorProposal -[:PROPOSAL_TARGETS]-> :Symbol`; a key that no longer resolves is loaded with `orphan: true` |
| `cg-annotations report` | Review list. Review = edit `status`, `reviewer`, `review_note` in the file and commit; the git diff is the record |

## Result on Mod/Surface

| Overriding methods | Already `override`/`final` | Declared by a macro | Outside the module | **Proposed** |
|---:|---:|---:|---:|---:|
| 189 | 105 | 82 | 2 | **0** |

Mod/Surface is clean: every overriding method it declares itself is marked. The 82 unmarked
ones are declared by FreeCAD macros (`DEF_STD_CMD_A`, `PROPERTY_HEADER_WITH_OVERRIDE`, ...).

## What supervising the proposer caught

The first run proposed 14 changes. A first-pass review against the source found **all 14
wrong**; each cause is now a rule with a unit test:

1. **Macro-declared commands proposed at their out-of-class definition.** 13 were
   `Cmd…::activated` / `isActive`, declared by `DEF_STD_CMD_A(...)` in `Command.cpp`; the
   proposer had no header declaration and fell back to the definition, where `override` is
   not allowed. Rule: classify every location as in-class declaration, out-of-class
   definition (`Owner::name(`) or macro; judge only an in-class declaration.
2. **A class local to a `.cpp`.** `EdgeSelection::allow` already had `override` on its in-class
   declaration in the `.cpp`; only header declarations had been considered.
3. **`template<>` specialisations** (found while testing the overlay with PartDesign): out-of-class
   definitions, often split over two lines. Rule: classify the whole statement.

The overlay was exercised end to end with throwaway proposals: 7 linked to their symbols, a
fabricated key loaded as an orphan, then the overlay was restored from the (empty) repo folder.

## Findings beyond the module

| Finding | Size | Notes |
|---|---|---|
| `DEF_STD_CMD_A` declares `activated` / `isActive` without `override` | 2,076 methods (+180 via `DEF_STD_CMD_ACL`) | One change in `src/Gui/Command.h` covers all commands; a wider change than a per-method proposal, and an upstream decision |
| Per-method candidates in the whole tree | 337 | 223 in Mod/Robot, mostly vendored code (`utilities/error.h`, `kdl_cp/` = Orocos KDL) that should be excluded; the other 114 are in Gui (42), Fem (42, mostly `HypothesisPy.h`), Material (11) and single digits elsewhere |
| Already marked | 10,554 of the tree's overriding methods | |

## Next options

1. **A module with real candidates**, e.g. Mod/Material (11) or Gui's `GestureNavigationStyle.cpp`
   (10): generate, review, then apply accepted ones with clang-tidy `modernize-use-override`
   and build - the first full supervised loop.
2. **A macro-level proposal** for `DEF_STD_CMD*` in `src/Gui/Command.h` - needs a proposal kind
   that targets a macro rather than a symbol.
3. **Vendored-code exclusion** (Robot's `kdl_cp`, `utilities`, and similar) before running
   proposers tree-wide.
