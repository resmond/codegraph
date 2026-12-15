# Compile database configuration - what is offered and what we set

<!-- Generated from compile-database.config.yaml by `uv run cg-scan-sources render`. Do not edit. -->

**Version described:** JSON Compilation Database format (Clang documentation, LLVM 21)  
**Checked against:** codegraph@513ac23, 2026-12-15  
**Run by:** `cg-extract-cpp`  
**Upstream:** [JSON Compilation Database Format Specification](https://clang.llvm.org/docs/JSONCompilationDatabase.html); [CMAKE_EXPORT_COMPILE_COMMANDS](https://cmake.org/cmake/help/latest/variable/CMAKE_EXPORT_COMPILE_COMMANDS.html); [Bear](https://github.com/rizsotto/Bear)

A compile database is a JSON list with one entry per compilation: the working directory, the source file, and the command that compiles it. The project's own build writes it (the night run's build step, profile [build] command); cg-extract-cpp reads it, turns each entry into a libclang parse of one translation unit, and so parses exactly what the build compiles, with the build's flags. What the database contains is therefore decided by each project's build and configure options, which are on the stream pages (Builds). This page is what codegraph does with any database. How the arguments are then changed for libclang (dropped and added ones, one entry per file): libclang.config.md. What an entry holds: compile-database.output.md.

Set up or read in: `packages/extract-cpp/src/codegraph_extract_cpp/toolchain.py`, `packages/extract-cpp/src/codegraph_extract_cpp/run.py`

Status: **chosen** = set on purpose; **declined** = considered and left unset, with a reason; **unreviewed** = left unset and nobody has recorded looking at it.

| Status | Options |
|---|---|
| chosen | 6 |
| declined | 0 |
| unreviewed | 6 |

## What can write a database

The format is written by build tools, not by codegraph. Which one a project uses is stream level; this lists what is offered.

| Option | Status | Ours | Default | Meaning |
|---|---|---|---|---|
| `CMAKE_EXPORT_COMPILE_COMMANDS=ON` - setting | chosen | FreeCAD (set by its own CMake presets) and OpenSCAD (its CMakeLists.txt sets it for its own three targets; the configure command in docs/projects.md turns it on for all, submodules included). | Off | CMake writes compile_commands.json into the build directory at configure time, for the Makefile and Ninja generators. |
| `bear -- make` - setting | chosen | LinuxCNC (autotools, which cannot write a database). | Not used. | Bear runs any build and records the compiler calls it makes; --append adds to an existing database instead of replacing it. |
| `ninja -t compdb` - setting | unreviewed |  | Not used. | Ninja prints a database for the rules of a build file, without building. |
| `clang -MJ FILE` - argument | unreviewed |  | Not used. | Each compiler call writes its own database fragment, to be joined afterwards. |

- `ninja -t compdb` - note: CMake's own export already covers the Ninja projects.

## Reading the database (toolchain.py, load_compile_db)

| Option | Status | Ours | Default | Meaning |
|---|---|---|---|---|
| `BUILD/compile_commands.json` - setting | chosen |  | Required for C and C++. | The file is read from the profile's cpp.build directory under its standard name. |
| `arguments before command` - setting | chosen | arguments when present, otherwise command split by shlex.split | Either; one is required. | An entry gives its command either as a list (arguments) or as one shell-escaped string (command); the format prefers arguments, since shell (un)escaping is a possible source of errors. |
| `shlex.split (POSIX shell rules)` - setting | chosen |  | Not applicable. | How a command string becomes arguments. The format says only double quotes and backslashes are special and no shell expansion is done; shlex also treats single quotes. |
| `paths relative to directory` - setting | chosen | The source path is joined to directory, include paths are made absolute, and libclang gets -working-directory. | Not applicable. | Paths in file and in the command are either absolute or relative to the entry's directory. |
| `output` - setting | unreviewed |  | Not applicable. | The optional name of what a compilation writes; it tells apart two compilations of the same file. |
| `entries for files that no longer exist` - setting | unreviewed |  | Not applicable. | A database written by an earlier build can list sources a later commit deleted; the format does not say what a reader should do with them. |
| `headers without an entry` - setting | unreviewed |  | Not applicable. | A database lists compilations, so headers appear only through the translation units that include them. |
| `cg-extract-cpp --match TEXT` - argument | unreviewed | Not passed by the night run. | Every entry. | codegraph's own - only entries whose source path contains this text. |

- `shlex.split (POSIX shell rules)` - note: FreeCAD's and OpenSCAD's databases use command (CMake), LinuxCNC's arguments (bear). A single quote inside a CMake command (a -D value with an apostrophe) would split differently from the format's rule; none was seen.
- `paths relative to directory` - why: Autotools under bear writes relative paths (LinuxCNC: -I., hal/hal_lib.c); a header found through a relative include directory is named outside the checkout and its declarations were lost (toolchain.py, _absolute_paths and load_compile_db).
- `output` - note: Not read. LinuxCNC compiles HAL sources twice (user space and real time); one entry per file is kept by number of arguments instead (libclang.config.md, one entry per source file). output would say which one was kept.
- `entries for files that no longer exist` - note: cg-extract-cpp hands them to libclang like the others. LinuxCNC's build command drops them after each build (bear --append keeps old entries); CMake rewrites the whole file at configure time, which an incremental build may not rerun.
- `headers without an entry` - note: A header that no compiled source includes (a template library part nobody uses, a header of a module switched off at configure time) is never parsed and is not in the graph.
- `cg-extract-cpp --match TEXT` - note: For trial runs on part of a project.

## Set per stream

Profile keys each stream sets for each of its projects (codegraph_schema/projects/*.toml). Every key a profile sets under [build] must be listed here (checked). Which translation units are skipped (cpp.skip_tu, cpp.skip_tu_names) is on the libclang page.

The values each stream gives them: [streams/](streams/).

| Profile key | Meaning | When not set |
|---|---|---|
| `build.command` | The night run's build step, run in the checkout before the extract; it brings the build, and so the database, up to the synced revision. Empty for a project with nothing to build. | No build step. |
| `cpp.build` | The build directory holding compile_commands.json, relative to the checkout. | Required for C and C++. |
