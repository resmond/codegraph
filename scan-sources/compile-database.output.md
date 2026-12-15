# Compile database output - what an entry holds and what codegraph uses

<!-- Generated from compile-database.output.yaml by `uv run cg-scan-sources render`. Do not edit. -->

**Version described:** JSON Compilation Database format (Clang documentation, LLVM 21)  
**Checked against:** codegraph@513ac23, 2026-12-15  
**Run by:** `cg-extract-cpp`  
**Upstream:** [JSON Compilation Database Format Specification](https://clang.llvm.org/docs/JSONCompilationDatabase.html)

compile_commands.json is a JSON array of command objects, one per compilation step of a translation unit. The same file may appear more than once (compiled in several configurations). cg-extract-cpp reads every entry, keeps one per source file, and parses each with the entry's own arguments; nothing of the database itself is loaded into the graph, but every translation unit, and through them every header, gets there because an entry named it. What each project's database held when last looked at is on the stream pages (Builds).

Set up or read in: `packages/extract-cpp/src/codegraph_extract_cpp/toolchain.py`

| Group | Offered | Consumed |
|---|---|---|
| [Fields of an entry](#entry-fields) | 5 | 4 |

<a id="entry-fields"></a>

## Fields of an entry

Offered by: JSON Compilation Database Format Specification, "Format"

### Consumed (4)

| Element | Meaning | Used for | Feeds | In |
|---|---|---|---|---|
| `directory` | The working directory of the compilation; all paths in the command or file fields are either absolute or relative to it. | Resolves the source and include paths; passed on as -working-directory |  | toolchain.py |
| `file` | The main translation unit source processed by this compilation step. | The translation unit to parse; it becomes a File (and the tu record), and its path decides skip_tu and which module it belongs to | code:File, code:Module, code:module_contains | toolchain.py |
| `arguments` | The compile command as a list of strings; arguments[0] is the executable. Preferred over command, since shell (un)escaping is a possible source of errors. | The flags of the parse, after the changes on the libclang page (compiler, -c, -o and the source removed; -cc1 entries dropped) |  | toolchain.py |
| `command` | The compile command as a single shell-escaped string; only double quotes and backslashes are special, and there is no shell expansion. Either arguments or command is required. | Split into arguments when arguments is absent (FreeCAD and OpenSCAD databases) |  | toolchain.py |

### Offered, not consumed (1)

| Element | Meaning |
|---|---|
| `output` | The name of the output created by this compilation step; optional. It can be used to distinguish different processing modes of the same input file. *Written by CMake and by bear for every entry here; would tell LinuxCNC's two configurations of one HAL source apart.* |
