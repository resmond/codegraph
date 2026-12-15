---
id: brief-2026-12-15-scan-sources-next-tools
kind: brief
track: T2
status: done
read_first:
  - scan-sources/README.md
  - scan-sources/libclang.config.yaml
  - scan-sources/streams/cadcam.yaml
  - packages/scan-sources/linkml/scan_sources.yaml
  - docs/extraction-tools.md
---
# Brief: scan-sources, the next tools

**Acting repository:** codegraph. **Origin:** conversations with the owner on 2026-12-15. The
libclang pilot was built and reviewed, then split into tool level and stream level. This brief
carries the design forward to the other tools the night run's parse depends on.

## What exists (read it before adding anything)

- **Two levels.**
  - *Tool level:* what codegraph does the same for every stream, in `<tool>.config.yaml` and
    `<tool>.output.yaml`.
  - *Stream level:* what one stream (a programme's projects with their own graph) chooses, in
    `streams/<stream>.yaml`, which only names the projects. Its page is rendered from the
    profiles, so no value is copied. Every profile belongs to exactly one stream.
- **Config records** list *everything* the tool offers at the version used, not only what we set.
  Each option has a status:
  - `chosen`: set on purpose, with a reason only if one was written down somewhere;
  - `declined`: considered and left unset, reason required;
  - `unreviewed`: left unset and nobody recorded looking at it.

  `note` holds our reading of what an option would change; it is not a decision. `token` is
  checked against the watched code, with comments and docstrings blanked out. `stream_keys` lists
  the profile keys a stream sets; every key a profile sets in the listed sections must appear.
- **Output records** list everything the tool gives back, with the upstream's own one-line
  meaning:
  - `consumed` is found in the watched code by a per-group token;
  - `name_clash` marks a name used on another class;
  - `use` says what we do with it, and `maps_to` which fact schema elements it feeds (checked);
  - large groups are `generated: true`, refreshed from the upstream's own sources by a command,
    and only `use`, `maps_to`, `note` and `name_clash` are hand-written.
- **The `.md` files are generated** (`uv run cg-scan-sources render`). Hand-written narrative
  pages were deferred, because they would change the process (decision
  `scan-sources-markdown-generated`).
- **Decisions behind it** are in cadcam-kg's decision tree: `scan-sources-in-codegraph` and
  `scan-sources-markdown-generated`.

## Next tools, in this order

1. **Python `ast`** (`cg-extract-py`). *Done 2026-12-15:* `python-ast.config.yaml` / `.output.yaml`,
   `cg-scan-sources refresh-ast`; it also covers `cg-lift-boundaries` (csg.py parses FreeCAD's
   files again). Read it as the second worked example.
   - *Config, small:* the `ast.parse` signature (`mode`, `type_comments`, `feature_version`,
     `optimize`), which Python version parses (the uv Python, 3.13), and how files are chosen
     (git pathspecs).
   - *Stream keys:* `python.paths`, `python.exclude`, `python.strip_prefix`, `flow.load`.
   - *Output:* the node classes of `ast` in 3.13, generated from the installed module, with the
     meaning from the Python documentation (cite the source, PSF licence), and the nodes
     `extract-py` consumes and what they feed.
2. **git** (`cg-extract-git`, `cg-history`, the night run's sync). *Done 2026-12-15:*
   `git.config.yaml` / `.output.yaml`, `cg-scan-sources refresh-git`; also covers the run's
   revision names, `cg-extract-py`'s file list and `cg-lift-boundaries`' reads at a revision.
   - *Config:* the flags of `git log` (`--numstat`, `--no-merges`, `--no-renames`, `--format`),
     `describe`, `merge-base`, `fetch` / `merge --ff-only`, with everything relevant they offer
     and leave unset (rename detection, `--first-parent`, mailmap, and so on).
   - *Stream keys:* `git.paths`, `git.suffixes`, `sync.policy`, `sync.branch`, `sync.ref`.
   - *Output:* the format placeholders and numstat fields, and what is consumed.
3. *Done 2026-12-15:* `compile-database.config.yaml` / `.output.yaml` (tool level: how any
   database is read) and `builds` in `streams/cadcam.yaml` (stream level: producer, configure
   options, the database's shape per project). **The compile database** (the projects' builds: CMake with
   `CMAKE_EXPORT_COMPILE_COMMANDS`, pixi, ninja, and `bear` for LinuxCNC).
   - Almost all *stream level*: `build.command` and each project's build choices.
   - *Tool level:* the JSON Compilation Database format (fields offered, which ones
     `load_compile_db` reads), plus a short record per build front end used.

## Scope

Only the outside tools above. The owner's wording on 2026-12-15 ("parse / analyse / import
streams and data-set meanings") named this topic loosely; it adds no task, such as file pairs
for codegraph's own stages.

## Done when

Each of the three tools has its config and output records, its stream keys are on the `cadcam`
stream page, `cg-scan-sources check` and the tests pass, and the README's tool table is updated.
