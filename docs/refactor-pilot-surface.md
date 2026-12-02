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

## Second trial: Mod/Material, the first full loop (2026-12-01)

Generate, review, apply, build - FreeCAD `15d345d6f9`, then `b2f7b0e94b` (the two commits in
between do not touch Mod/Material).

1. **Generate and review.** `cg-propose missing-override --module Mod/Material` drafted 11
   proposals. Each was checked against the source and its evidence query; all 11 were accepted.
2. **Apply.** clang-tidy `modernize-use-override` on a proposal branch in a separate worktree
   (fixes exported from the main tree's compile database, paths rewritten to the worktree, then
   `clang-apply-replacements`), so the main checkout and its build were never touched.
3. **Build: failed** after 7 minutes, in 14 translation units, all at the same line:

   ```
   src/Mod/Material/App/MaterialValue.h:39:5: error: 'getTypeId' overrides a member function
   but is not marked 'override' [-Werror,-Winconsistent-missing-override]
   ```

**Finding: an override proposal is not per method, it is per class.** Once one overriding
member of a class is marked `override`, clang requires it on every overriding member of that
class (`-Winconsistent-missing-override`, an error under FreeCAD's `-Werror`). Proposal
`rp-missing-override-90ef2361` marked `MaterialValue`'s destructor, while `TYPESYSTEM_HEADER()`
on line 39 declares `getTypeId()` without `override`. The proposer had skipped `getTypeId` as
macro-generated - correct for that method on its own, wrong for the class it belongs to.

Every proposal was right taken alone, so a review that looks at one proposal at a time cannot
catch this; only the build did. Two consequences:

- **Rule (commit a1627f5, 7 tests):** a class with proposals is judged as a whole
  (`apply_class_rule`). An unmarked member declared by `TYPESYSTEM_HEADER`,
  `EXTENSION_TYPESYSTEM_HEADER` or `EXTENSION_PROPERTY_HEADER` gets one companion proposal that
  switches the macro to its exact `*_WITH_OVERRIDE` variant (`change.tool: manual`,
  `applies_with` the class's proposals); any other unmarked macro drops the class's proposals
  (`class-inconsistent`). `PROPERTY_HEADER` is not switched: its variant also adds
  `getClassName()` and static asserts. Qt's `Q_OBJECT` is exempt, since it turns the warning
  off for its own declarations. Re-run on Mod/Material: the same 11 proposals plus
  `rp-missing-override-ce546003` (the macro switch, `status: proposed` - awaiting review).
- **The build is part of the review.** A proposal is not `applied` until the proposal branch
  builds and the module's tests pass on it and on the unchanged tree (before/after, with
  `scripts/build-worktree.sh <worktree> --tests <Module>`). The macro and the warning flag are
  not facts the graph holds, so this kind of error stays a build-time check, not a graph query.

Result with the macro switch applied (branch commit `033bbcf913`, against FreeCAD `b2f7b0e94b`):
**full build passes** (59 min, no `-Winconsistent-missing-override` left); Material's tests pass
on the proposal branch and on the unchanged tree alike - C++ 37 passed, Python 16 OK on both.

## Next options

1. ~~**A module with real candidates**~~ - done for Mod/Material (above). Gui's
   `GestureNavigationStyle.cpp` (10) is the next candidate.
2. **A macro-level proposal** for `DEF_STD_CMD*` in `src/Gui/Command.h` - needs a proposal kind
   that targets a macro rather than a symbol.
3. **Vendored-code exclusion** (Robot's `kdl_cp`, `utilities`, and similar) before running
   proposers tree-wide.
