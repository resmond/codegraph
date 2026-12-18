# Extraction tools: what each one reads, what it gives, what it follows

Written 2026-12-11 from the code at `7587165`; schema 0.5 records added the same day. This page describes how codegraph gets its facts
about C, C++, Python and git history today, for FreeCAD, OpenSCAD, NodeGraphQt and LinuxCNC:
the tools, the facts we expect from each, what they cannot see, and the formats and standards
they follow. It is meant to be the starting point for deciding what to add or change.
How to build each project and what is parsed: [projects.md](projects.md). Why the tools and
versions were chosen: [decisions.md](decisions.md) §3. How to query the result:
[schema-guide.md](schema-guide.md). Missing facts that sessions have hit: [graph-gaps.md](graph-gaps.md). Where code crosses
between languages and programs: [boundaries.md](boundaries.md). Every option each outside tool offers (set or not) and
everything it outputs (used or not): [scan-sources/](../scan-sources/README.md).

## 1. The pipeline at a glance

| Stage | Tool (package) | Reads | Writes | Projects |
|---|---|---|---|---|
| Build for analysis | the project's own build, from its profile `[build]` | the checkout | `compile_commands.json` | FreeCAD, OpenSCAD, LinuxCNC |
| C and C++ | `cg-extract-cpp` (`extract-cpp`) | `compile_commands.json` + sources, through libclang 21.1.8 | `<run>/tus/*.jsonl` (one file per translation unit), `runs.jsonl`, `progress.log`, `failures.jsonl` | FreeCAD, OpenSCAD, LinuxCNC |
| Python | `cg-extract-py` (`extract-py`) | git-tracked `.py` files, through Python's `ast` | `<run>/python.jsonl` | FreeCAD, NodeGraphQt, LinuxCNC |
| History | `cg-extract-git` (`extract-git`) | `git log --numstat` | `<run>/git.jsonl` | all |
| Load | `cg-load` (`store`) | a run directory | Neo4j: replaces that project's fact nodes | all |
| Enrich: types | `cg-lift-types`, `cg-scan-types` (`freecad-types`) | loaded facts + FreeCAD source text at the run's revision | Neo4j: FreeCAD type-system nodes | FreeCAD only |
| Enrich: review | `cg-annotations` (`annotations`), `cg-propose` (`proposer`) | `annotations/*.yaml` in this repo; loaded facts + source | Neo4j overlay; new proposal files | FreeCAD only |

`scripts/nightly.sh` runs these stages for each project every night. Each extractor writes
**regenerable facts** into `~/.cache/codegraph/runs/<date>-<project>-<rev>/`. The only
irreplaceable data are the annotation files, which are kept in git (decisions §2).

## 2. Formats and standards

| What | Standard or format | Where it is used |
|---|---|---|
| Build input | [Clang JSON Compilation Database](https://clang.llvm.org/docs/JSONCompilationDatabase.html) (`compile_commands.json`, `arguments` or `command`, plus `directory`) | Written by CMake (`CMAKE_EXPORT_COMPILE_COMMANDS`: FreeCAD, OpenSCAD) or by `bear` around autotools `make` (LinuxCNC) |
| Parser | libclang C API 21.1.8 (Ubuntu `libclang-21.so.1`) through the `clang==21.1.7` Python bindings. One call, `clang_getOverriddenCursors`, is made through ctypes because the bindings do not wrap it | `extract-cpp` |
| C/C++ symbol identity | Clang **USR** (Unified Symbol Resolution) strings, e.g. `c:@N@App@S@Document@F@recompute#` | `Symbol.usr`. USRs stay the same across runs and translation units as long as the signature does not change |
| Python identity | Dotted module path from the file path, then `.Class.func` (not resolved through `sys.path`) | `PyModule/PyClass/PyFunc.id` |
| Python parser | CPython `ast` from the uv Python (3.13/3.14) | `extract-py` |
| History | `git log --no-merges --numstat --no-renames` | `extract-git` |
| Fact files | **JSON Lines** (one compact JSON object per line, UTF-8), each record typed by `t`; written atomically (`.tmp` then rename) by `codegraph_schema.JsonlWriter` | every extractor |
| Fact schema version | `SCHEMA_VERSION = "0.4"` in every `run` record | `codegraph_schema` |
| Graph schema | [LinkML](https://linkml.io/) 0.4.0: `packages/schema/linkml/code_analysis.yaml` (facts) and `packages/freecad-types/linkml/freecad_types.yaml` (FreeCAD types). Tests check that the labels and relationships the code writes match it exactly | `store`, `freecad-types` |
| Vocabularies the schema maps to | W3C PROV-O (`Run` = `prov:Activity`), schema.org, CodeMeta | `prefixes` and `*_mappings` in the LinkML. The namespace `w3id.org/codegraph` is a placeholder and is not registered (milestone "Public namespaces") |
| Store | Neo4j 5.26 LTS property graph. Every fact node has a `project` and a `uid` = `<project>:<key>` | `store` |
| Annotations | YAML files in `annotations/`, keyed by USR or Python qualified name | `annotations` |

**Not used:** SCIP, LSIF, Kythe, the clangd index, tree-sitter, Doxygen XML, and any
static-analysis report format (SARIF, clang-tidy, cppcheck). None of them is read or written
today. §8 lists them for the discussion.

## 3. C and C++: `cg-extract-cpp`

### How it parses

- It parses each translation unit in `compile_commands.json`, one TU per source file. A file
  compiled more than once (LinuxCNC builds HAL code for both `-DULAPI` and `-DRTAPI`) is parsed
  only from the entry with the most arguments.
- Before the entry's own flags it adds the compiler's real include search list (`-nostdinc
  -nostdinc++ -isystem ...` and the resource dir), plus `-ferror-limit=0`. `.c` files get the C
  search list. Relative paths are resolved with `-working-directory`.
- It refuses to run unless libclang and the project's compiler have the same `x.y.z`.
- The profile's `skip_tu` and `skip_tu_names` rules leave out vendored code (`3rdParty/`,
  `submodules/`) and Qt `moc_`/`qrc_` units.
- It runs in parallel (6 workers by default, restarted after 40 TUs each). It can resume: a TU
  whose output file already exists is skipped.
- It walks only cursors that lie in **project files** (the profile's `project_dirs` plus the
  build dir, minus `exclude`). A header is walked once per worker process, and the loader merges
  the duplicates.

### What it records

| Record `t` | Fact | Detail |
|---|---|---|
| `run` | the run | tool, schema, project, `git describe`, compiler and libclang versions, TU counts |
| `tu` | each translation unit | parse and walk seconds, error count, the first 20 error diagnostics, record counts, headers walked |
| `sym` | declarations and definitions: functions, function templates, methods, constructors, destructors, conversions; classes, structs, unions, class templates and partial specialisations; namespaces, enums, fields, typedefs and aliases, variables at namespace or class scope | `usr`, `kind` (libclang cursor kind), `name`, `qname`, `file`, `line`/`end` (extent), `def`, `parent` (semantic parent USR), `access`; functions also get `sig` (type spelling) and `flags` (virtual, pure, static, const); fields, variables and types get `type` (spelling) |
| `metric` | each function **definition** | `lines`, `cc`: 1 + if/for/range-for/while/do/case/`?:`/catch + `&&`/`||` |
| `edge calls` | function -> callee, one edge per pair | `n` (number of call sites), `sites` (unique `file:line:col`, at most 200). Covers every `CALL_EXPR` whose target has a USR, including constructor calls and overloaded operators |
| `edge uses_type` | function -> type | every `TYPE_REF` in the body or signature |
| `edge inherits` | class -> base | `access`. A base that is a template instance points at the template |
| `edge overrides` | method -> the method it **directly** overrides | from `clang_getOverriddenCursors` |
| `edge includes` | file -> file | one per `#include` line, with `line`; also lines whose header was already included. `project` says whether the target is project code |
| `edge refs` (0.5) | function, or a namespace-scope variable's initialiser -> a function it names **without calling** it | `n`, `sites`, like `calls`. Covers `&Module::makeBox`, callbacks, function-pointer table entries. The callee expression of a call is not a reference. Loaded as `REFERENCES` |
| `callarg` (0.5) | a call with a string literal, an enum constant or a function among its arguments | `src`, `callee`, `site`, `args`: one value per argument, `{"s"}`, `{"enum"}`, `{"fn", "name"}`, `{"var", "name"}` (a namespace- or class-scope variable or a static: not locals or parameters) or `null`. An implicit conversion (`"text"` to `std::string`) is not a call of its own: its literal is the argument's value. Read by `cg-lift-boundaries`; not loaded |
| `ret` (0.5) | a function returns a string literal (`std::string name() const { return "cube"; }`) | `src`, `site`, `s`. Through casts and the implicit construction of a `std::string`. Read by `cg-lift-boundaries` (OpenSCAD's CSG node names); not loaded |
| `init` (0.5) | a namespace-scope variable with a brace initialiser that holds strings or functions | `var`, `type`, `file`, `line`, `rows` (one per element of an array of structs). Values as in `callarg`, plus `{"field", "path"}` for an `offsetof` (e.g. `status.task.mode`), `{"var", "name"}` for a variable named (a table pointer), and `"at"` (the field) on designated initialisers (`.tp_name = ...`). Function-local `static` tables are included. Covers `PyMethodDef`, `PyMemberDef`, `PyGetSetDef`, `PyModuleDef`, `PyTypeObject`. Read by `cg-lift-boundaries`; not loaded |

- `edge writes` / `edge reads` (0.7): a function's body writes or reads a field or a
  namespace- or class-scope variable of the project, with `ops` on writes (`assign`,
  `compound`, `incdec`, `init`, `call`, `item`, `part`; schema guide). On FreeCAD's `src/App`
  (129 TUs): 6.6k write and 13.8k read edges beside 50k call edges; about 4% more walk time.

- `cppblock` / `cppflow` (0.7): control flow of each function in files under the profile's
  `[flow] cpp_paths` (or `--flow-path`), built from statement cursors (`flow.py`) on the core
  shared with Python (`codegraph_schema.cfg`): structural keys, dominators, `every_path`,
  `every_valid_path`, edge kinds as in Python plus `guard`, `case` and `goto`. The loader adds
  `INTO` from call sites and `WRITES` / `READS` by block. On FreeCAD's `src/App` (129 TUs,
  10,087 functions): 34k blocks, 40k `NEXT`, 9.3k `INTO`; the TU files grow from 64 to 101 MB;
  walk time unchanged within noise. On the dag-mutation pilot's 58 targets, "a primitive call
  on every valid path" (the cut, query 31) agrees with Opus on 54, the hand-tuned static walk
  on 53 (`experiments/static-dag`).

A constructor's written initializer list is one block, `init`, between `entry` and the body. On
FreeCAD bee2c38680 the lists held about 4,300 of the 4,446 calls, writes and reads that fell
outside any block before it was added (2026-12-11).

### What it does not record (known blind spots)

1. **The preprocessor.** One configuration per file: code under `#if` branches that are not
   taken is not in the graph. In LinuxCNC that drops the `ULAPI` side of HAL. Macro definitions
   and macro expansions are not recorded, even though the parse keeps the detailed processing
   record. Methods that a macro declares (`PROPERTY_HEADER_*`, `Q_OBJECT`) are located at the
   macro line.
2. **Uses other than calls and type references.** *Partly closed in schema 0.5:* references to
   functions (`&f`, callbacks, function tables) are `refs` edges, and the string and enum keys at
   registration calls and in initialiser tables are `callarg` and `init` records. Still not
   recorded: reading or writing a variable or field (step 7 of the boundaries plan needs field
   writes), and references to variables.
3. **Indirect and virtual calls.** A call is recorded against the callee libclang names: the
   statically named method for a virtual call, and for a call through a pointer whatever the
   pointer expression references, never the functions it may point at. Virtual targets can be
   found by following `OVERRIDES` from the named method.
4. **Templates.** Template bodies are walked as written, not per instantiation. A call inside a
   template whose target depends on the template parameters has no referenced cursor, so it is
   dropped.
5. **Fine-grained structure.** Local variables, parameters, enum constants, lambdas (their calls
   count as calls of the enclosing function), implicit destructor calls, exceptions thrown, and
   `goto`/`default` (not counted in `cc`) are not recorded.
6. **Code outside the project.** Qt, OpenCASCADE, std, Boost and vendored code produce no
   symbols. A call, base or type that targets them becomes an `External` stub with only a USR
   and a name.
7. **Comments and documentation.** Doxygen comments (`raw_comment`) are not read.
8. **Generated code's origin.** Generated sources are parsed as project code. Nothing links
   them to their source of truth: `.comp` for LinuxCNC (graph gap 2026-12-11), `.y`/`.l` for
   OpenSCAD, `.ui` and `.pyi`-driven Python bindings for FreeCAD. `#line` directives are not
   checked yet.

## 4. Python: `cg-extract-py`

It parses every git-tracked file matching the profile's `[python]` paths. It records:

- `pymod`: file, lines, the first 200 characters of the docstring
- `pyclass`: bases as source text
- `pyfunc`: method or not, argument count, `cc`, decorators as text, nesting
- `edge imports`: module -> imported name, with the `from` names and the line
- `pycall` (0.5): every call, from the enclosing function, class body or module, with `callee`
  text, line, column and a tier:
  - `local`: a name defined in the module;
  - `import`: through the module's imports, with the dotted `target`;
  - `self`: `self.m()` / `cls.m()`, with the class;
  - `name`: by attribute name only.

  Builtins are skipped. `pyclass.base_ids` holds the bases resolved the same way. The loader
  turns calls that resolve inside the project into `CALLS {n, sites, tier}`. On FreeCAD
  (bee2c38680), of 366,524 calls: local 99% resolved, import 30%, self 49%, name (273,073) 0%.
  About 194k of the name calls are `addNode` / `addVolume` / `addFace` in FEM test meshes.
- `pyerror`: files that do not parse
- `pyattr` (0.7): attribute access per scope. `self.x` / `cls.x` in methods are written
  (`assign`, `augment`, `del`, `item`, `call` by mutating method name) or read; class bodies'
  own assignments are `define` writes. Writes and reads of other objects (`obj.Label = x`) are kept
  with their base as text, for the boundary lift.
  `recv` on `pyattr` and `pycall`, and `pyret` (what a function returns), give the origins of the
  object: Python text that starts at an import, a parameter or a literal (`receivers.py`). Calls that may reach
  project functions also carry what they pass: `args`, `kw` (origins, null when unknown), `star`. The loader makes `:PyField` nodes in the most basic class that sets each
  name. FreeCAD: 7.9k fields, 12.9k write and 17.0k read edges.
- `pyblock` and `pyflow` (0.6), in their own file `flow.jsonl`: the control-flow graph of each
  function (`flow.py`). A block is a run of statements with one way in; its key is a structural
  path (`body.1.orelse.0`), so it stays put when code further down changes (ready for revision
  time). Edges carry a kind (`true`, `false`, `loop`, `done`, `back`, `break`, `continue`,
  `return`, `raise`, `except`, `case`, `nomatch`, `fall`). Each block also carries its immediate
  dominator and two "on every path" flags from post-dominance: `every_path` ignores raising
  exits, `every_exit` counts them. The loader takes the file only for a profile with
  `[flow] load = true` (graphkit-core) or `cg-load --flow`, and adds `INTO` from the block
  holding each resolved call to the callee's `entry` block.
- *Objects of project classes* (2026-12-11): `pyfield` records what each class attribute is given, and
  origins name `self`, `cls` and `super()`. The loader (`codegraph_store/pytypes.py`, any Python
  project) turns `op.run()` into `CALLS {tier: 'typed'}` when every assignment seen to `op` is
  understood. FreeCAD: 2,382 more edges; in 3,229 of its Python tests the predicted method ran at
  947 of the 954 call sites exercised, a subclass's override at the other 7. Not followed:
  objects stored on a module of another package (`FreeCADGui.draftToolBar`), `with ... as`,
  tuple unpacking.

  Size (2026-12-11, extraction only): graphkit-core 7,543 blocks, 8,638 `NEXT`, 1,153 `INTO`;
  NodeGraphQt 5,659 / 6,121 / 775; FreeCAD Python 160,546 / 184,725 / 30,541 (`flow.jsonl`
  105 MB beside a 74 MB `python.jsonl`; the whole Python extract takes 22 s), against 226k
  FreeCAD nodes in the graph today. Every run writes `flow.jsonl`; loading it is the choice: on for graphkit-core, NodeGraphQt
  and FreeCAD (2026-12-11; `cg-load --no-flow` for a load without).

  Blind spots: `and`/`or`, conditional expressions and comprehensions do not branch; `assert`
  and exceptions outside a `try` make no edge; a `with` is assumed not to swallow exceptions;
  `return` or `break` inside a `try` skips its `finally`; `yield` is not a branch.

What it does not record: attribute use, types, and inheritance as edges (`bases` is a list of
strings). Calls that resolve outside the project are kept in `python.jsonl` but not loaded:
FreeCAD's C++ modules (`FreeCAD.Vector`, `Part.*`, `Path.Command`), PySide, the standard
library, and calls by attribute name. They are the boundary between Python and C++
([boundaries.md](boundaries.md)), together with FreeCAD's `*Py` bindings, the `.pyi` stubs, and
LinuxCNC's `linuxcnc` and `hal` modules.

## 5. History: `cg-extract-git`

It reads `git log` over the profile's `[git]` paths and suffixes, skipping merges and without
rename detection. It records:

- `churn` per file: commits, lines added and deleted, first and last commit time, number of
  authors, top three authors
- `cochange`: file pairs changed in the same commit at least 3 times, ignoring commits that touch
  more than 30 files

There is nothing per commit or per symbol: `Commit` and `Repository` are `status: planned` in the
schema. A renamed file starts its history again.

## 6. Loading: `cg-load`

`cg-load` builds the graph in memory (`store/model.py`), then replaces that project's fact nodes
in one load and checks the counts.

- **Merging duplicates.** There is one node per USR. Its location is the definition, or failing
  that the first declaration; `locs` lists every place it was seen when there is more than one.
  Edges are merged on (kind, src, dst). `calls.n` is the maximum over TUs and `sites` is the
  union.
- **Files.** `lang` is `py` or `cpp` from the suffix (C counts as `cpp`), otherwise `other`.
  `test` comes from path patterns. `generated` means the path is under `build/` or the build
  dir, or matches the profile's `[cpp] generated` prefixes (LinuxCNC: `src/objects/`). `external`
  means the path is absolute.
- **Modules.** The profile's `module_rule` sets them: `freecad` (`src/Mod/X` -> `Mod/X`) or
  `depth:N`.

## 7. Enrichment

| Step | What it adds | Projects |
|---|---|---|
| `cg-lift-types` | FreeCAD's type system from the class facts: `DocumentObjectType`, `ExtensionType`, `ViewProviderType`, `PropertyType`, with `DERIVES_FROM`, `HAS_EXTENSION`, `DECLARES_PROPERTY`, `IMPLEMENTED_BY` | FreeCAD |
| `cg-scan-types` | What clang does not see, read from source text at fact-given lines: `HAS_VIEW_PROVIDER`, property group and doc, `*Python` types, Python feature types, `Workbench` | FreeCAD |
| `cg-annotations load` | Reviewed refactor proposals as `:Annotation:RefactorProposal` | FreeCAD |
| `cg-propose missing-override` | Drafts proposals from `OVERRIDES` + source text | FreeCAD |

`cg-load` accepts these steps only for FreeCAD (the `codegraph.post_load` entry points).
**OpenSCAD and LinuxCNC get no enrichment.** For them the graph holds only the generic facts in
§3–§5. The LinuxCNC equivalents would be HAL components, pins, parameters and functions; NML
messages; and the link from `.comp` to C. None of them is designed yet.

## 8. Coverage by project (graph as loaded 2026-12-11)

| | FreeCAD | OpenSCAD | LinuxCNC | NodeGraphQt |
|---|---|---|---|---|
| Revision | `weekly-2026.12.02-79-gbee2c38680` | `openscad-2026.11-RC1-66-gd7bcd06a6` | not loaded yet (first night run 2026-12-11) | `v0.6.44` |
| Languages extracted | C++, Python, git | C++, git | C, C++, Python, git | Python, git |
| Symbols (non-external) / externals | 135,971 / 46,246 | 17,877 / 9,170 | - | - |
| CALLS / OVERRIDES / INHERITS | 436,201 / 24,905 / 7,017 | 30,739 / 825 / 410 | - | - |
| Enrichment | types, scan, annotations | none | none | none |

## 9. Found while writing this page

1. *Fixed 2026-12-11:* the loader's C++ suffixes had no `.hh`, so LinuxCNC's 87 `.hh` headers
   would have loaded with `lang: other`.
2. *Fixed 2026-12-11:* `generated` was true only under `build/`, so LinuxCNC's `src/objects/`
   (C generated from the 132 `.comp` files) would have loaded as hand-written code. Profiles now
   list such prefixes in `[cpp] generated`.
3. `lang` does not tell C from C++.
4. The C extractor's module docstring and record list in `codegraph_schema/__init__.py` still
   say "schema 0.3" and "FreeCAD". The stage tables in [tool-tasks.md](tool-tasks.md) §1 still
   give schema 0.2 counts.

## 10. Alternatives not in use, for the discussion

Each of these is a candidate either to replace a stage or to sit beside one. None has been
evaluated here.

| Option | Could give us | Touches |
|---|---|---|
| SCIP (with `scip-clang`) or LSIF | A standard index format: definitions, references (all uses, not only calls), hover docs. It could be exchanged with other tools | §3 items 2 and 7; the JSONL format |
| clangd background index | References and the call hierarchy as the editor sees them | §3 item 2 |
| Clang AST matchers or a clang plugin (C++) | Full instantiation-level facts, macro expansions, `#line` origins | §3 items 1, 4, 8 |
| tree-sitter | A parse without a build, covering every `#if` branch, but without types | §3 item 1; projects without a compile database |
| Doxygen XML | Documentation, groups, and a second view of the call graph | §3 item 7 |
| clang-tidy, cppcheck, clang static analyzer (SARIF out) | Findings next to the facts: clang-tidy (and ruff for Python) are read by `cg-findings` since 2026-12-17 (`:Finding`, `:Rule`) | enrichment |
| Python: `jedi`, `pyright` or a type-aware call graph | Python calls and the resolution of names | §4 |
| PyDriller or per-commit records | `Commit` nodes, renames, history per symbol | §5 |
