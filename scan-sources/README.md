# scan-sources: the outside tools the extractors parse with

Records at two levels.

**Tool level:** what codegraph does the same for every stream. Two records per outside tool that
the night run's parse depends on:

| File | Says |
|---|---|
| `<tool>.config.yaml` | Everything the tool offers to set at the version we use, codegraph's value, where it is set, and a status: **chosen** (set on purpose, with the reason where one was written down), **declined** (considered and left unset, with a reason) or **unreviewed** (left unset; nobody has recorded looking at it). What we do *not* set is recorded as carefully as what we do. Also `stream_keys`: the profile keys a stream sets for this tool, with their meaning and default. |
| `<tool>.output.yaml` | Everything the tool gives back, with the upstream's documented meaning; which parts the extractors consume, what for, and which fact schema elements (`code:...`) they feed. |

**Stream level:** what one stream chooses. A stream is one programme's set of projects, loaded
into that programme's own graph. One record per stream, `streams/<stream>.yaml`, names its
projects. Its page shows the values the projects' profiles give every tool's stream keys, with the
reasons written at the end of the profile lines. It also records, by hand, each C and C++ project's build
(`builds`): what writes its compile database, where the configure step is written down, the
configure options that decide which code is compiled (and so parsed), and what the database held
when last looked at. Every project that parses C or C++ needs one (checked). The values are not copied into the record: they
are read from the profiles when the page is rendered, so a profile change makes the page stale
and the test fails until it is rendered again. A command reads the record and profiles of the stream
it works for ([../docs/streams.md](../docs/streams.md)); every profile of the stream is one of its
record's projects. The cadcam stream's profiles still live in codegraph's package
(`packages/schema/src/codegraph_schema/projects/`) and its record here; when they move out to their
programme, the stream record moves with them.

The `.md` beside each YAML file is **generated** (`uv run cg-scan-sources render`); never edit it.
The YAML is the only source. *Possible later change:* hand-written `.md` narratives (reasoning,
trade-offs, what to try next) beside the YAML. That would change the process: the freshness test
would no longer cover them, the drift checks would have to say which file holds a fact, and the
rule that the YAML is the only source would need restating.

The overview of all extraction tools and their blind spots stays in
[docs/extraction-tools.md](../docs/extraction-tools.md); these records are the complete detail
under it.

## Tools

Streams: [cadcam](streams/cadcam.md).

| Tool | Configuration | Output | Status |
|---|---|---|---|
| libclang (C, C++) | [libclang.config.md](libclang.config.md) | [libclang.output.md](libclang.output.md) | pilot, 2026-12-15 |
| compile database (the projects' builds) | [compile-database.config.md](compile-database.config.md) | [compile-database.output.md](compile-database.output.md) | 2026-12-15 |
| Python `ast` | [python-ast.config.md](python-ast.config.md) | [python-ast.output.md](python-ast.output.md) | 2026-12-15 |
| git | [git.config.md](git.config.md) | [git.output.md](git.output.md) | 2026-12-15 |

## Checks (`packages/scan-sources/tests`, `uv run cg-scan-sources check`)

- Each record validates against the schema `packages/scan-sources/linkml/scan_sources.yaml`.
- Each `.md` is current.
- **Config:** an option's `token` appears in the watched code (comments and docstrings left out)
  exactly when its status is chosen, so a flag set or removed in the code without updating the
  record fails. Every key a profile sets under a tool's `stream_keys.sections` is listed there.
- **Streams:** every project named has a profile, and every profile of the stream is named.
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

## Refreshing after a version change (Python `ast`)

1. Fetch `Doc/library/ast.rst` for the interpreter's tag (`v3.13.18` now), e.g.
   `https://raw.githubusercontent.com/python/cpython/v3.13.18/Doc/library/ast.rst`.
2. `uv run cg-scan-sources refresh-ast path/to/ast.rst`: rewrites the generated groups of
   `python-ast.output.yaml` from the running interpreter's `ast` module (classes, categories,
   grammar lines, helpers, consumed) and the page (meanings), keeps the hand fields, and renders.
3. Update `version` and `as_of` in both records; review `python-ast.config.yaml` against the new
   signature of `ast.parse` and the compile flags by hand.

The meanings are the Python documentation's (PSF licence), quoted with their source.

## Refreshing after a version change (git)

1. Fetch `Documentation/pretty-formats.adoc` for the installed release (`v2.53.0` now), e.g.
   `https://raw.githubusercontent.com/git/git/v2.53.0/Documentation/pretty-formats.adoc`.
2. `uv run cg-scan-sources refresh-git path/to/pretty-formats.adoc`: rewrites the commit
   placeholders of `git.output.yaml` (names, meanings, consumed), keeps the hand fields, sets
   `version` from `git --version`, and renders.
3. Update `version` and `as_of` in `git.config.yaml` and review its options against the new
   release notes by hand; the other groups of `git.output.yaml` are hand-written.

The meanings are git's documentation (GPL-2.0), quoted with their source.
