# scan-sources: the outside tools the extractors parse with

For each outside tool that the night run's parse depends on, two records:

| File | Says |
|---|---|
| `<tool>.config.yaml` | Everything the tool offers to set at the version we use, our value, where it is set, and a status: **chosen** (set on purpose, with the reason where one was written down), **declined** (considered and left unset, with a reason) or **unreviewed** (left unset; nobody has recorded looking at it). What we do *not* set is recorded as carefully as what we do. |
| `<tool>.output.yaml` | Everything the tool gives back, with the upstream's documented meaning; which parts the extractors consume, what for, and which fact schema elements (`code:...`) they feed. |

The `.md` beside each YAML file is **generated** (`uv run cg-scan-sources render`); never edit it.
The YAML is the only source. *Possible later change:* hand-written `.md` narratives (reasoning,
trade-offs, what to try next) beside the YAML. That would change the process: the freshness test
would no longer cover them, the drift checks would have to say which file holds a fact, and the
rule that the YAML is the only source would need restating.

The overview of all extraction tools and their blind spots stays in
[docs/extraction-tools.md](../docs/extraction-tools.md); these records are the complete detail
under it.

## Tools

| Tool | Configuration | Output | Status |
|---|---|---|---|
| libclang (C, C++) | [libclang.config.md](libclang.config.md) | [libclang.output.md](libclang.output.md) | pilot, 2026-12-15 |
| compile database (the projects' builds) | - | - | planned |
| Python `ast` | - | - | planned |
| git | - | - | planned |

## Checks (`packages/scan-sources/tests`, `uv run cg-scan-sources check`)

- Each record validates against the schema `packages/scan-sources/linkml/scan_sources.yaml`.
- Each `.md` is current.
- **Config:** an option's `token` appears in the watched code (comments and docstrings left out)
  exactly when its status is chosen, so a flag set or removed in the code without updating the
  record fails. `per_project` values equal the project profiles' values.
- **Output:** `consumed` agrees with the watched code (by name; `name_clash` records a name that
  is used on another class); `maps_to` names exist in the fact schema; the generated groups list
  every kind the installed bindings offer, so a bindings upgrade without a refresh fails.

## Refreshing after a version change (libclang)

1. Fetch `clang/include/clang-c/Index.h` for the new release tag (Ubuntu's package does not
   install it).
2. `uv run cg-scan-sources refresh-libclang path/to/Index.h`: rewrites the generated groups of
   `libclang.output.yaml` (names, values, docs, consumed), keeps `use`, `maps_to`, `note` and
   `name_clash`, and renders.
3. Update `version` and `as_of` in both records; review `libclang.config.yaml` against the new
   header's `CXTranslationUnit_Flags` and `CXIndexOptions` by hand.

The upstream documentation sentences are LLVM's (Apache-2.0 WITH LLVM-exception), quoted with
their source.
