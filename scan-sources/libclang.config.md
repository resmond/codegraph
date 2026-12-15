# libclang configuration - what is offered and what we set

<!-- Generated from libclang.config.yaml by `uv run cg-scan-sources render`. Do not edit. -->

**Version described:** libclang 21.1.8 (Ubuntu libclang-21.so.1); Python bindings clang==21.1.7  
**Checked against:** codegraph@e4f0b2b, 2026-12-15  
**Run by:** `cg-extract-cpp`  
**Upstream:** [clang-c/Index.h at llvmorg-21.1.8 (index, parse flags)](https://github.com/llvm/llvm-project/blob/llvmorg-21.1.8/clang/include/clang-c/Index.h); [Python bindings clang/cindex.py at llvmorg-21.1.7](https://github.com/llvm/llvm-project/blob/llvmorg-21.1.7/clang/bindings/python/clang/cindex.py); [Clang command line argument reference](https://clang.llvm.org/docs/ClangCommandLineReference.html); [JSON Compilation Database format](https://clang.llvm.org/docs/JSONCompilationDatabase.html)

cg-extract-cpp parses each translation unit of a project's compile_commands.json with libclang, through the Python bindings. Four things decide what libclang sees: which library is loaded, how the index is created, the flags passed to the parse call, and the compiler arguments (the build's own, plus a few codegraph adds so that libclang finds the same headers as the real compiler). Before a run, codegraph refuses to start unless the library and the project's compiler have the same x.y.z (toolchain.py, check_versions). What is parsed at all is set per project in the profiles (last two groups). How the output is read: libclang.output.md.

Set up or read in: `packages/extract-cpp/src/codegraph_extract_cpp/extract.py`, `packages/extract-cpp/src/codegraph_extract_cpp/run.py`, `packages/extract-cpp/src/codegraph_extract_cpp/toolchain.py`

Status: **chosen** = set on purpose; **declined** = considered and left unset, with a reason; **unreviewed** = left unset and nobody has recorded looking at it.

| Status | Options |
|---|---|
| chosen | 23 |
| declined | 0 |
| unreviewed | 27 |

## Which library is loaded

| Option | Status | Ours | Default | Meaning |
|---|---|---|---|---|
| `Config.set_library_file` - bindings | chosen | /usr/lib/llvm-21/lib/libclang-21.so.1 | The bindings search the system for libclang.so. | Load libclang from this exact file. |
| `Config.set_library_path` - bindings | unreviewed |  | Not set. | Load libclang from this directory, under the default file name. |
| `Config.set_compatibility_check` - bindings | unreviewed |  | On. | Whether the bindings check that each C function they call exists in the loaded library with the expected signature. |

- `Config.set_library_file` - why: It must be the same clang version as the project's compiler. FreeCAD's pixi environment also holds libclang.so.13, which is clang 23: with clang 21's builtin headers it failed on x86 SIMD built-ins and truncated translation units at 20 errors (toolchain.py; docs/projects.md, Why the compiler version matters; docs/build-log-2026-11.md).
- `Config.set_library_path` - note: set_library_file names the exact library instead.

## How the index is created

The extractor calls Index.create() once per worker process (run.py). The bindings wrap only clang_createIndex; the richer clang_createIndexWithOptions (CXIndexOptions) is C API only.

| Option | Status | Ours | Default | Meaning |
|---|---|---|---|---|
| `Index.create(excludeDecls)` (`clang_createIndex(excludeDeclarationsFromPCH)`) - bindings | unreviewed |  | Off. | Leave out declarations that come from a precompiled header when visiting. |
| `displayDiagnostics` (`clang_createIndex(displayDiagnostics)`) - c-api | unreviewed |  | The bindings always pass 0 (off). | Print diagnostics to stderr while parsing. |
| `ThreadBackgroundPriorityForIndexing / ForEditing` (`CXIndexOptions, clang_CXIndex_setGlobalOptions`) - c-api | unreviewed |  | Depends on the process environment. | Run libclang's own worker threads at background priority. |
| `StorePreamblesInMemory` (`CXIndexOptions`) - c-api | unreviewed |  | Temporary files. | Keep precompiled preambles in memory rather than in temporary files. |
| `PreambleStoragePath` (`CXIndexOptions`) - c-api | unreviewed |  | The system temporary directory. | Directory for temporary preamble files. |
| `InvocationEmissionPath` (`CXIndexOptions`) - c-api | unreviewed |  | No log. | Directory where libclang logs certain invocations. |

- `Index.create(excludeDecls)` - note: No precompiled headers are used, so it would change nothing.
- `displayDiagnostics` - note: Diagnostics are read from the translation unit instead (errors only, into the tu record).
- `StorePreamblesInMemory` - note: No preambles are built (see PrecompiledPreamble).
- `InvocationEmissionPath` - note: Could record the exact invocation of a translation unit that crashes a worker.

## The parse call

Index.parse(path, args, unsaved_files, options), which the bindings implement with clang_parseTranslationUnit; one call per translation unit (extract.py, TuExtractor.run).

| Option | Status | Ours | Default | Meaning |
|---|---|---|---|---|
| `args` - bindings | chosen | codegraph's base arguments, then the entry's own (next two groups) | None. | Compiler arguments for this translation unit. |
| `unsaved_files` - bindings | unreviewed |  | None; files are read from disk. | File contents to use instead of what is on disk. |
| `options` - bindings | chosen | PARSE_DETAILED_PROCESSING_RECORD | 0 (none). | Bit flags for the translation unit (next group). |

## Translation unit flags (CXTranslationUnit_Flags)

Every flag libclang 21 offers. The bindings name seven of them (PARSE_*); the rest can be passed as their number. The extractor sets one.

| Option | Status | Ours | Default | Meaning |
|---|---|---|---|---|
| `PARSE_DETAILED_PROCESSING_RECORD` (`CXTranslationUnit_DetailedPreprocessingRecord (0x01)`) - bindings | chosen | on | Off. | Keep a detailed preprocessing record: macro definitions and expansions and inclusion directives become cursors. Costs memory and parse time. |
| `PARSE_INCOMPLETE` (`CXTranslationUnit_Incomplete (0x02)`) - bindings | unreviewed |  | Off. | Treat the translation unit as incomplete: skip the semantic analysis done at its end, such as implicit template instantiation. Meant for building precompiled headers. |
| `PARSE_PRECOMPILED_PREAMBLE` (`CXTranslationUnit_PrecompiledPreamble (0x04)`) - bindings | unreviewed |  | Off. | Build an implicit precompiled header of the leading includes, to speed up reparsing. |
| `PARSE_CACHE_COMPLETION_RESULTS` (`CXTranslationUnit_CacheCompletionResults (0x08)`) - bindings | unreviewed |  | Off. | Cache code-completion results with each reparse. |
| `CXTranslationUnit_ForSerialization` (`0x10`) - flag-value | unreviewed |  | Off. | The translation unit will be saved with clang_saveTranslationUnit. |
| `CXTranslationUnit_CXXChainedPCH` (`0x20`) - flag-value | unreviewed |  | Off. | Chained precompiled preambles in C++. Deprecated upstream. |
| `PARSE_SKIP_FUNCTION_BODIES` (`CXTranslationUnit_SkipFunctionBodies (0x40)`) - bindings | unreviewed |  | Off. | Skip function and method bodies; declarations only. |
| `PARSE_INCLUDE_BRIEF_COMMENTS_IN_CODE_COMPLETION` (`CXTranslationUnit_IncludeBriefCommentsInCodeCompletion (0x80)`) - bindings | unreviewed |  | Off. | Include brief documentation comments in code-completion results. |
| `CXTranslationUnit_CreatePreambleOnFirstParse` (`0x100`) - flag-value | unreviewed |  | Off. | Build the precompiled preamble on the first parse rather than the first reparse. |
| `CXTranslationUnit_KeepGoing` (`0x200`) - flag-value | unreviewed |  | Off. | Do not stop processing at a fatal error, such as an include file that cannot be found; report as much as possible instead. |
| `CXTranslationUnit_SingleFileParse` (`0x400`) - flag-value | unreviewed |  | Off. | Preprocess only the main file, without entering its includes. |
| `CXTranslationUnit_LimitSkipFunctionBodiesToPreamble` (`0x800`) - flag-value | unreviewed |  | Off. | With SkipFunctionBodies, skip bodies only in the preamble (the leading includes), not in the main file. |
| `CXTranslationUnit_IncludeAttributedTypes` (`0x1000`) - flag-value | unreviewed |  | Off. | Report attributed types (e.g. nullability) as types of their own. |
| `CXTranslationUnit_VisitImplicitAttributes` (`0x2000`) - flag-value | unreviewed |  | Off. | Visit attributes the compiler adds implicitly, not only those written. |
| `CXTranslationUnit_IgnoreNonErrorsFromIncludedFiles` (`0x4000`) - flag-value | unreviewed |  | Off. | Leave warnings and notes from included files out of the diagnostics. |
| `CXTranslationUnit_RetainExcludedConditionalBlocks` (`0x8000`) - flag-value | unreviewed |  | Off. | Do not let the preprocessor skip conditional blocks that are excluded (#if branches not taken). |

- `PARSE_DETAILED_PROCESSING_RECORD` - why: INCLUSION_DIRECTIVE cursors give every #include line, with its line number, also for a header that is already included; TranslationUnit.get_includes lists only headers actually entered (graph gap 2026-11-29, fixed in schema 0.3).; note: The macro definitions and expansions it also gives are not read (extraction-tools.md §3, blind spot 1).
- `PARSE_PRECOMPILED_PREAMBLE` - note: Each translation unit is parsed once, so there is no reparse to speed up.
- `PARSE_CACHE_COMPLETION_RESULTS` - note: Code completion is not used.
- `PARSE_SKIP_FUNCTION_BODIES` - note: Would remove calls, references, writes, reads and control flow, which all come from bodies.
- `PARSE_INCLUDE_BRIEF_COMMENTS_IN_CODE_COMPLETION` - note: Code completion is not used.
- `CXTranslationUnit_KeepGoing` - note: -ferror-limit=0 keeps ordinary errors from stopping a translation unit; this flag is about fatal ones. Worth a trial on translation units whose tu record shows errors.
- `CXTranslationUnit_IgnoreNonErrorsFromIncludedFiles` - note: Only errors are kept anyway; it could make reading diagnostics faster.
- `CXTranslationUnit_RetainExcludedConditionalBlocks` - note: Bears on blind spot 1 (code under #if branches not taken is not in the graph; in LinuxCNC the ULAPI side of HAL). Needs a trial to see what the cursor walk then gives.

## Compiler arguments codegraph adds or changes

Put before (or made from) each compile_commands.json entry's own arguments, so that libclang finds the same headers as the real compiler (toolchain.py, base_args and load_compile_db).

| Option | Status | Ours | Default | Meaning |
|---|---|---|---|---|
| `-ferror-limit=0` - argument | chosen | 0 | 20 | Stop after this many errors (0 = no limit). |
| `-nostdinc` - argument | chosen | set, then the compiler's own list as -isystem | Searched. | Do not search the standard system include directories. |
| `-nostdinc++` - argument | chosen | set for C++ only | Searched. | Do not search the standard C++ library include directories. |
| `-resource-dir` - argument | chosen | the project compiler's -print-resource-dir | Next to libclang. | Where clang's builtin headers (stddef.h, intrinsics) are. |
| `-isystem` - argument | chosen | every directory in the compiler's own search list (clang++ -E -v), C or C++ as the file needs |  | Add a system include directory. |
| `-working-directory` - argument | chosen | the entry's directory | The process's current directory. | Resolve relative paths against this directory. |
| `compiler, -c, -o FILE, the source file; -cc1 entries` - argument | chosen | removed; whole entries for clang's internal -cc1 invocations (recorded by bear) are skipped |  | Parts of a compile command that are not compiler flags for a parse. |
| `the build's own flags (-std, -D, -I, -f..., -W...)` - argument | chosen | taken unchanged from compile_commands.json |  | Language standard, macros, include paths and options as the project is built. |
| `one entry per source file` - argument | chosen | the entry with the most arguments; ties keep the first |  | A file compiled more than once (LinuxCNC builds HAL code with both -DULAPI and -DRTAPI) has several entries. |
| `-fparse-all-comments` - argument | unreviewed |  | Off. | Treat every comment as documentation, not only Doxygen-style ones. |
| `-w / -Wno-everything` - argument | unreviewed |  | Warnings as the build sets them. | Suppress all warnings. |
| `-fdelayed-template-parsing` - argument | unreviewed |  | Off on Linux. | Parse template function bodies only when instantiated (MSVC behaviour). |

- `-ferror-limit=0` - why: Never stop a translation unit early; errors are counted in the tu record instead (toolchain.py).
- `-nostdinc` - why: libclang ignores the conda compiler's .cfg include setup, so the real compiler's search list is passed explicitly instead (toolchain.py).
- `-nostdinc++` - why: Unused in C, and an error under -Werror there (LinuxCNC's module_helper.c) (toolchain.py).
- `-resource-dir` - why: The builtin headers must be the project compiler's own (toolchain.py).
- `-working-directory` - why: Autotools builds recorded with bear (LinuxCNC) use relative paths; include paths are also made absolute so that headers count as project files (toolchain.py, load_compile_db).
- `compiler, -c, -o FILE, the source file; -cc1 entries` - why: libclang takes the source and flags separately and cannot parse -cc1 invocations (toolchain.py).
- `the build's own flags (-std, -D, -I, -f..., -W...)` - why: The parse reproduces the build: the project is configured with a clang that matches libclang (docs/projects.md, Why the compiler version matters).
- `one entry per source file` - why: The more specific configuration (run.py). The other configuration's code is not in the graph (blind spot 1).
- `-fparse-all-comments` - note: Comments are not read at all yet (blind spot 7).
- `-w / -Wno-everything` - note: Warnings are discarded after the parse; suppressing them might save time.

## What is parsed, per project (profile [cpp] and [flow])

codegraph's own options, not libclang's, but they decide which translation units and which cursors reach the extractor. Values are checked against packages/schema/src/codegraph_schema/projects/*.toml; projects without C++ have none.

| Option | Status | Ours | Default | Meaning |
|---|---|---|---|---|
| `cpp.compiler` - profile | chosen | freecad: `.pixi/envs/default/bin/clang++`; linuxcnc: `/usr/bin/clang++-21`; openscad: `/usr/bin/clang++-21` |  | The clang++ the project was built with; it gives the include search list and resource dir, and must match libclang's version. |
| `cpp.build` - profile | chosen | freecad: `build/release`; linuxcnc: `build/analytics`; openscad: `build/release` |  | The build directory holding compile_commands.json, relative to the checkout. |
| `cpp.project_dirs` - profile | chosen | freecad: `src, tests`; linuxcnc: `src, include`; openscad: `src` |  | Directories whose cursors are walked (plus the build directory, for generated files). |
| `cpp.exclude` - profile | chosen | freecad: `/3rdParty/`; linuxcnc: (none); openscad: `/submodules/` |  | Paths inside project_dirs that are not project code (vendored); their cursors are not walked. |
| `cpp.skip_tu` - profile | chosen | freecad: `/3rdParty/`; linuxcnc: (none); openscad: `/submodules/` |  | Translation units under these paths are not parsed at all. |
| `cpp.skip_tu_names` - profile | chosen | freecad: `qrc_, moc_, mocs_compilation.cpp`; linuxcnc: `qrc_, moc_`; openscad: `qrc_, moc_, mocs_compilation.cpp` |  | Translation units whose file name starts with or is one of these are not parsed (Qt's generated moc and qrc units). |
| `cpp.generated` - profile | chosen | linuxcnc: `src/objects/` |  | Paths of generated sources; parsed as project code and marked File.generated. |
| `flow.cpp_paths` - profile | chosen | freecad: `src/` |  | Functions in files under these paths also get their control flow recorded (schema 0.7). |

## How the parse is run (cg-extract-cpp)

codegraph's own command-line options; the night run uses their defaults.

| Option | Status | Ours | Default | Meaning |
|---|---|---|---|---|
| `--workers` - argument | chosen | 6 |  | Parallel worker processes, each with its own libclang index. |
| `--maxtasks` - argument | chosen | 40 |  | Translation units a worker parses before it is replaced by a fresh process. |
