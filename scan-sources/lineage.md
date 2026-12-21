# Lineage: where each kind of fact comes from

<!-- Generated from the scan-sources records and the fact schema by `uv run cg-scan-sources render`. Do not edit. -->

For each kind of fact the graph stores, the fact-schema element behind it and the
outside tools' elements that feed it, with their documented meaning; then what each
project's build leaves out. The same is written to the graph after the night run's loads
(`cg-scan-sources load`: `:FactKind`, `:ToolElement`, `:ParseTool`, `:ToolOption`,
`:BuildOption`, `:Stage`). A relationship name alone is not a kind: CALLS is `calls`
from a C++ Function and `py_calls` from Python, told apart by the labels at its ends.

## Tools

| Tool | Version | Options: chosen / declined / unreviewed | Elements consumed |
|---|---|---|---|
| clang-tidy | clang-tidy 21.1.8 (LLVM 21) | 0 / 0 / 0 | 6 |
| compile-database | JSON Compilation Database format (Clang documentation, LLVM 21) | 6 / 0 / 6 | 4 |
| git | git 2.53.0 | 21 / 7 / 0 | 18 |
| libclang | libclang 21.1.8 (Ubuntu libclang-21.so.1); Python bindings clang==21.1.7 | 15 / 0 / 27 | 107 |
| python-ast | Python 3.13.18 (CPython, uv-managed); module ast | 3 / 0 / 7 | 64 |
| ruff | ruff 0.17.6 (SARIF 2.1.0) | 0 / 0 / 0 | 8 |

Projects and the tools they use (from the profiles' stream keys):

- `freecad`: compile-database, git, libclang, python-ast
- `graphkit-core`: git, python-ast
- `linuxcnc`: compile-database, git, libclang, python-ast
- `nodegraphqt`: git, python-ast
- `openscad`: compile-database, git, libclang
- `qt-graphkit`: git, python-ast
- `qt-graphkit-app`: git, python-ast

## Kinds of fact fed by an outside tool

| In the graph | Fact schema | Fed by |
|---|---|---|
| `:BasicBlock` | `code:BasicBlock` | libclang `CONDITIONAL_OPERATOR`: The ?:; libclang `CXX_THROW_EXPR`: [C++ 15] C++ Throw Expression.; libclang `LABEL_STMT`: A labelled statement in a function.; libclang `COMPOUND_STMT`: A group of statements like { stmt stmt }.; libclang `CASE_STMT`: A case statement.; libclang `DEFAULT_STMT`: A default statement.; libclang `IF_STMT`: An if statement; libclang `SWITCH_STMT`: A switch statement.; libclang `WHILE_STMT`: A while statement.; libclang `DO_STMT`: A do statement.; libclang `FOR_STMT`: A for statement.; libclang `GOTO_STMT`: A goto statement.; libclang `CONTINUE_STMT`: A continue statement.; libclang `BREAK_STMT`: A break statement.; libclang `RETURN_STMT`: A return statement.; libclang `CXX_CATCH_STMT`: C++'s catch statement.; libclang `CXX_TRY_STMT`: C++'s try statement.; libclang `CXX_FOR_RANGE_STMT`: C++'s for (* :; python-ast `AsyncFor`: async for loops and async with context managers.; python-ast `AsyncWith`: async for loops and async with context managers.; python-ast `Break`: The break and continue statements.; python-ast `Continue`: The break and continue statements.; python-ast `For`: A for loop.; python-ast `If`: An if statement.; python-ast `Match`: A match statement.; python-ast `MatchAs`: A match "as-pattern", capture pattern or wildcard pattern.; python-ast `Raise`: A raise statement.; python-ast `Return`: A return statement.; python-ast `Try`: try blocks.; python-ast `TryStar`: try blocks which are followed by except* clauses.; python-ast `While`: A while loop.; python-ast `With`: A with block. |
| `(Function)-[:CALLS]->(Symbol)` | `code:calls` | libclang `CALL_EXPR`: An expression that calls a function.; libclang `referenced` |
| `(None)-[:CALLS]->(None)` | `code:py_calls` | python-ast `AsyncFunctionDef`: An async def function definition.; python-ast `Call`: A function call.; python-ast `FunctionDef`: A function definition. |
| `(Symbol)-[:CONTAINS]->(Symbol)` | `code:contains_sym` | libclang `STRUCT_DECL`: A C or C++ struct.; libclang `UNION_DECL`: A C or C++ union.; libclang `CLASS_DECL`: A C++ class.; libclang `FUNCTION_DECL`: A function.; libclang `CXX_METHOD`: A C++ class method.; libclang `NAMESPACE`: A C++ namespace.; libclang `CONSTRUCTOR`: A C++ constructor.; libclang `DESTRUCTOR`: A C++ destructor.; libclang `CONVERSION_FUNCTION`: A C++ conversion function.; libclang `FUNCTION_TEMPLATE`: A C++ function template.; libclang `CLASS_TEMPLATE`: A C++ class template.; libclang `CLASS_TEMPLATE_PARTIAL_SPECIALIZATION`: A C++ class template partial specialization.; libclang `semantic_parent` |
| `(Function)-[:CONTAINS]->(BasicBlock)` | `code:cpp_flow_contains` | libclang `CONDITIONAL_OPERATOR`: The ?:; libclang `CXX_THROW_EXPR`: [C++ 15] C++ Throw Expression.; libclang `LABEL_STMT`: A labelled statement in a function.; libclang `COMPOUND_STMT`: A group of statements like { stmt stmt }.; libclang `CASE_STMT`: A case statement.; libclang `DEFAULT_STMT`: A default statement.; libclang `IF_STMT`: An if statement; libclang `SWITCH_STMT`: A switch statement.; libclang `WHILE_STMT`: A while statement.; libclang `DO_STMT`: A do statement.; libclang `FOR_STMT`: A for statement.; libclang `GOTO_STMT`: A goto statement.; libclang `CONTINUE_STMT`: A continue statement.; libclang `BREAK_STMT`: A break statement.; libclang `RETURN_STMT`: A return statement.; libclang `CXX_CATCH_STMT`: C++'s catch statement.; libclang `CXX_TRY_STMT`: C++'s try statement.; libclang `CXX_FOR_RANGE_STMT`: C++'s for (* : |
| `(PyFunc)-[:CONTAINS]->(BasicBlock)` | `code:flow_contains` | python-ast `AsyncFor`: async for loops and async with context managers.; python-ast `AsyncFunctionDef`: An async def function definition.; python-ast `AsyncWith`: async for loops and async with context managers.; python-ast `Break`: The break and continue statements.; python-ast `Continue`: The break and continue statements.; python-ast `For`: A for loop.; python-ast `FunctionDef`: A function definition.; python-ast `If`: An if statement.; python-ast `Match`: A match statement.; python-ast `MatchAs`: A match "as-pattern", capture pattern or wildcard pattern.; python-ast `Raise`: A raise statement.; python-ast `Return`: A return statement.; python-ast `Try`: try blocks.; python-ast `TryStar`: try blocks which are followed by except* clauses.; python-ast `While`: A while loop.; python-ast `With`: A with block. |
| `(Module)-[:CONTAINS]->(File)` | `code:module_contains` | compile-database `file`: The main translation unit source processed by this compilation step.; git `ls-files`: Tracked paths, one per line, relative to the checkout.; libclang `name`: Return the complete file and path name of the file. |
| `(None)-[:CONTAINS]->(None)` | `code:py_contains` | python-ast `AsyncFunctionDef`: An async def function definition.; python-ast `ClassDef`: A class definition.; python-ast `FunctionDef`: A function definition. |
| `(PyClass)-[:CONTAINS]->(PyField)` | `code:py_field` | python-ast `ClassDef`: A class definition. |
| `(File)-[:CO_CHANGED]->(File)` | `code:co_changed` | git `path`: The file's path from the top of the checkout; quoted in C style when it holds unusual bytes (core.quotePath), shown as old => new when renames are detected. |
| `:Class` | `code:Class` | libclang `STRUCT_DECL`: A C or C++ struct.; libclang `UNION_DECL`: A C or C++ union.; libclang `CLASS_DECL`: A C++ class.; libclang `CLASS_TEMPLATE`: A C++ class template.; libclang `CLASS_TEMPLATE_PARTIAL_SPECIALIZATION`: A C++ class template partial specialization. |
| `(Symbol)-[:DECLARED_IN]->(File)` | `code:declared_in` | libclang `STRUCT_DECL`: A C or C++ struct.; libclang `UNION_DECL`: A C or C++ union.; libclang `CLASS_DECL`: A C++ class.; libclang `FUNCTION_DECL`: A function.; libclang `CXX_METHOD`: A C++ class method.; libclang `CONSTRUCTOR`: A C++ constructor.; libclang `DESTRUCTOR`: A C++ destructor.; libclang `CONVERSION_FUNCTION`: A C++ conversion function.; libclang `FUNCTION_TEMPLATE`: A C++ function template.; libclang `CLASS_TEMPLATE`: A C++ class template.; libclang `CLASS_TEMPLATE_PARTIAL_SPECIALIZATION`: A C++ class template partial specialization. |
| `(PyModule)-[:DECLARED_IN]->(File)` | `code:py_declared_in` | git `ls-files`: Tracked paths, one per line, relative to the checkout.; python-ast `Module`: A Python module, as with file input. |
| `:Enum` | `code:Enum` | libclang `ENUM_DECL`: An enumeration. |
| `:External` | `code:External` | libclang `get_usr`; libclang `referenced` |
| `(Finding)-[:FOUND_IN]->(File)` | `code:finding_in_file` | clang-tidy `file`: The file the diagnostic is in.; ruff `artifactLocation`: The location of the artifact (the file). |
| `(Finding)-[:FOUND_IN]->(Function)` | `code:finding_in_function` | clang-tidy `line`: The line of the diagnostic. |
| `(Finding)-[:FOUND_IN]->(PyFunc)` | `code:finding_in_pyfunc` | ruff `startLine`: The line number of the first character in the region. |
| `:Field` | `code:Field` | libclang `FIELD_DECL`: A field (in C) or non-static data member (in C++) in a struct, union, or C++ class. |
| `:File` | `code:File` | compile-database `file`: The main translation unit source processed by this compilation step.; git `%aN`: Author name (respecting .mailmap, see git-shortlog or git-blame); git `%at`: Author date, UNIX timestamp; git `added`: Number of lines added; - for a binary file.; git `deleted`: Number of lines deleted; - for a binary file.; git `path`: The file's path from the top of the checkout; quoted in C style when it holds unusual bytes (core.quotePath), shown as old => new when renames are detected.; git `ls-files`: Tracked paths, one per line, relative to the checkout.; libclang `name`: Return the complete file and path name of the file. |
| `:Finding` | `code:Finding` | clang-tidy `file`: The file the diagnostic is in.; ruff `ruleId`: The stable identifier of the rule that was evaluated to produce the result. |
| `:Function` | `code:Function` | libclang `FUNCTION_DECL`: A function.; libclang `CXX_METHOD`: A C++ class method.; libclang `CONSTRUCTOR`: A C++ constructor.; libclang `DESTRUCTOR`: A C++ destructor.; libclang `CONVERSION_FUNCTION`: A C++ conversion function.; libclang `FUNCTION_TEMPLATE`: A C++ function template.; libclang `is_const_method`; libclang `is_pure_virtual_method`; libclang `is_static_method`; libclang `is_virtual_method` |
| `(PyModule)-[:IMPORTS]->(None)` | `code:imports` | python-ast `Import`: An import statement.; python-ast `ImportFrom`: Represents from x import y. |
| `(File)-[:INCLUDES]->(File)` | `code:includes` | libclang `INCLUSION_DIRECTIVE`; libclang `get_included_file` |
| `(Class)-[:INHERITS]->(Symbol)` | `code:inherits` | libclang `CXX_BASE_SPECIFIER`; libclang `access_specifier` |
| `(BasicBlock)-[:INTO]->(BasicBlock)` | `code:into` | libclang `CALL_EXPR`: An expression that calls a function. |
| `:Module` | `code:Module` | compile-database `file`: The main translation unit source processed by this compilation step.; git `ls-files`: Tracked paths, one per line, relative to the checkout.; libclang `name`: Return the complete file and path name of the file. |
| `(BasicBlock)-[:NEXT]->(BasicBlock)` | `code:next_block` | libclang `CONDITIONAL_OPERATOR`: The ?:; libclang `CXX_THROW_EXPR`: [C++ 15] C++ Throw Expression.; libclang `LABEL_STMT`: A labelled statement in a function.; libclang `COMPOUND_STMT`: A group of statements like { stmt stmt }.; libclang `CASE_STMT`: A case statement.; libclang `DEFAULT_STMT`: A default statement.; libclang `IF_STMT`: An if statement; libclang `SWITCH_STMT`: A switch statement.; libclang `WHILE_STMT`: A while statement.; libclang `DO_STMT`: A do statement.; libclang `FOR_STMT`: A for statement.; libclang `GOTO_STMT`: A goto statement.; libclang `CONTINUE_STMT`: A continue statement.; libclang `BREAK_STMT`: A break statement.; libclang `RETURN_STMT`: A return statement.; libclang `CXX_CATCH_STMT`: C++'s catch statement.; libclang `CXX_TRY_STMT`: C++'s try statement.; libclang `CXX_FOR_RANGE_STMT`: C++'s for (* :; python-ast `AsyncFor`: async for loops and async with context managers.; python-ast `AsyncWith`: async for loops and async with context managers.; python-ast `Break`: The break and continue statements.; python-ast `Continue`: The break and continue statements.; python-ast `For`: A for loop.; python-ast `If`: An if statement.; python-ast `Match`: A match statement.; python-ast `MatchAs`: A match "as-pattern", capture pattern or wildcard pattern.; python-ast `Raise`: A raise statement.; python-ast `Return`: A return statement.; python-ast `Try`: try blocks.; python-ast `TryStar`: try blocks which are followed by except* clauses.; python-ast `While`: A while loop.; python-ast `With`: A with block. |
| `:Namespace` | `code:Namespace` | libclang `NAMESPACE`: A C++ namespace. |
| `(Finding)-[:OF_RULE]->(Rule)` | `code:finding_rule` | clang-tidy `checks`: The check that reported it, and its aliases (one check can have several names).; ruff `ruleId`: The stable identifier of the rule that was evaluated to produce the result. |
| `(Function)-[:OVERRIDES]->(Function)` | `code:overrides` | libclang `clang_getOverriddenCursors`: Determine the set of methods that are overridden by the given method. |
| `:PyClass` | `code:PyClass` | python-ast `ClassDef`: A class definition. |
| `:PyExternal` | `code:PyExternal` | python-ast `Import`: An import statement.; python-ast `ImportFrom`: Represents from x import y. |
| `:PyField` | `code:PyField` | python-ast `Attribute`: Attribute access, e.g.; python-ast `ClassDef`: A class definition. |
| `:PyFunc` | `code:PyFunc` | python-ast `AsyncFunctionDef`: An async def function definition.; python-ast `FunctionDef`: A function definition. |
| `:PyModule` | `code:PyModule` | python-ast `Module`: A Python module, as with file input. |
| `(BasicBlock)-[:READS]->(Symbol)` | `code:cpp_flow_reads` | libclang `DECL_REF_EXPR`: An expression that refers to some value declaration, such as a function, variable, or enumerator.; libclang `MEMBER_REF_EXPR`: An expression that refers to a member of a struct, union, class, Objective-C class, etc. |
| `(BasicBlock)-[:READS]->(PyField)` | `code:flow_reads` | python-ast `Attribute`: Attribute access, e.g. |
| `(PyFunc)-[:READS]->(PyField)` | `code:py_reads` | python-ast `Attribute`: Attribute access, e.g.; python-ast `FunctionDef`: A function definition. |
| `(Function)-[:READS]->(Symbol)` | `code:reads` | libclang `DECL_REF_EXPR`: An expression that refers to some value declaration, such as a function, variable, or enumerator.; libclang `MEMBER_REF_EXPR`: An expression that refers to a member of a struct, union, class, Objective-C class, etc. |
| `(Symbol)-[:REFERENCES]->(Symbol)` | `code:references` | libclang `DECL_REF_EXPR`: An expression that refers to some value declaration, such as a function, variable, or enumerator.; libclang `referenced` |
| `:Rule` | `code:Rule` | clang-tidy `checks`: The check that reported it, and its aliases (one check can have several names).; ruff `ruleId`: The stable identifier of the rule that was evaluated to produce the result. |
| `:Run` | `code:Run` | libclang `clang_getClangVersion`: Return a version string, suitable for showing to a user, but not intended to be parsed (the format is not guaranteed to be stable). |
| `:Symbol` | `code:Symbol` | libclang `get_usr`; libclang `spelling` |
| `:Type` | `code:Type` | libclang `TYPEDEF_DECL`: A typedef.; libclang `TYPE_ALIAS_DECL`: A C++ alias declaration |
| `(Function)-[:USES_TYPE]->(Symbol)` | `code:uses_type` | libclang `TYPE_REF`: A reference to a type declaration.; libclang `referenced`; libclang `get_declaration`: Return the cursor for the declaration of the given type. |
| `:Variable` | `code:Variable` | libclang `VAR_DECL`: A variable. |
| `(BasicBlock)-[:WRITES]->(Symbol)` | `code:cpp_flow_writes` | libclang `MEMBER_REF`: A reference to a member of a struct, union, or class that occurs in some non-expression context, e.g., a designated initializer.; libclang `DECL_REF_EXPR`: An expression that refers to some value declaration, such as a function, variable, or enumerator.; libclang `MEMBER_REF_EXPR`: An expression that refers to a member of a struct, union, class, Objective-C class, etc.; libclang `ARRAY_SUBSCRIPT_EXPR`: [C99 6.5.2.1] Array Subscripting.; libclang `BINARY_OPERATOR`: A builtin binary operation expression such as "x + y" or "x <= y".; libclang `COMPOUND_ASSIGNMENT_OPERATOR`: Compound assignment such as "+=". |
| `(BasicBlock)-[:WRITES]->(PyField)` | `code:flow_writes` | python-ast `Attribute`: Attribute access, e.g.; python-ast `Del`: Variable references can be used to load the value of a variable, to assign a new value to it, or to delete it.; python-ast `Store`: Variable references can be used to load the value of a variable, to assign a new value to it, or to delete it. |
| `(PyFunc)-[:WRITES]->(PyField)` | `code:py_writes` | python-ast `AnnAssign`: An assignment with a type annotation.; python-ast `Assign`: An assignment.; python-ast `Attribute`: Attribute access, e.g.; python-ast `AugAssign`: Augmented assignment, such as a += 1.; python-ast `Del`: Variable references can be used to load the value of a variable, to assign a new value to it, or to delete it.; python-ast `FunctionDef`: A function definition.; python-ast `Store`: Variable references can be used to load the value of a variable, to assign a new value to it, or to delete it.; python-ast `Subscript`: A subscript, such as l[1]. |
| `(Function)-[:WRITES]->(Symbol)` | `code:writes` | libclang `MEMBER_REF`: A reference to a member of a struct, union, or class that occurs in some non-expression context, e.g., a designated initializer.; libclang `DECL_REF_EXPR`: An expression that refers to some value declaration, such as a function, variable, or enumerator.; libclang `MEMBER_REF_EXPR`: An expression that refers to a member of a struct, union, class, Objective-C class, etc.; libclang `ARRAY_SUBSCRIPT_EXPR`: [C99 6.5.2.1] Array Subscripting.; libclang `BINARY_OPERATOR`: A builtin binary operation expression such as "x + y" or "x <= y".; libclang `COMPOUND_ASSIGNMENT_OPERATOR`: Compound assignment such as "+=". |

## Kinds of fact made by codegraph's own stages

From `stages.yaml` (and, for the FreeCAD types schema, its `derived` annotation). Every
kind of fact in the two schemas is fed by a tool above or made by a stage here (a test).

| Stage | Makes | Takes from the graph | Runs | Also reads |
|---|---|---|---|---|
| `cg-lift-boundaries`: Finds where code crosses a language or process boundary (Python bindings of C++, OpenSCAD export, LinuxCNC's Python and C) and links each side to the endpoint, with a trust per link. | `Boundary`, `DECLARES`, `Endpoint`, `GENERATES`, `HAS_ENDPOINT`, `IMPLEMENTS`, `USES` | Run | git, python-ast | The loaded runs' fact files (tus/*.jsonl, python.jsonl) and the source text the rules need at the run's revision (binding stubs *.pyi and named files, read with git). |
| `cg-structure`: Gives every source file its users, size and cluster, and writes one Cluster per group, computed from the links already loaded (no model). | `Cluster` | CALLS, File, INHERITS, PyClass, PyField, PyFunc, PyModule, READS, REFERENCES, Symbol, USES_TYPE, WRITES | - |  |
| `cg-lift-types`: Lifts FreeCAD's own type system (object, extension, view-provider and property types) from the C++ classes, their bases and fields, in Cypher only. | `DECLARES_PROPERTY`, `DERIVES_FROM`, `DocumentObjectType`, `ExtensionType`, `HAS_EXTENSION`, `IMPLEMENTED_BY`, `PROVIDES_TYPE`, `PropertyType`, `ViewProviderType` | CONTAINS, Class, Field, INHERITS, Symbol | - |  |
| `cg-scan-types`: Adds what clang's facts cannot show (registration macros, Python proxies and bases, property groups and docs, CREATES) by reading source text at line ranges the facts give. | `BASED_ON`, `CREATES`, `DECLARES_PROPERTY`, `DocumentObjectType`, `GUI_CLASS`, `HAS_VIEW_PROVIDER`, `Workbench` | CONTAINS, Class, DECLARES_PROPERTY, DERIVES_FROM, DocumentObjectType, File, Function, PropertyType, PyClass, PyFunc, PyModule, Run, Symbol | git, python-ast | The FreeCAD checkout at the loaded run's revision (checked against the run). |
| `cg-annotations`: Recreates the human records kept as files (annotations, refactor proposals, trace points) on the loaded facts after every load (`cg-load --annotations`). | `AT`, `Annotation`, `PROPOSAL_TARGETS`, `RefactorProposal`, `TracePoint` | BasicBlock, Function, OVERRIDES, Symbol | - | codegraph's annotations/ folder (records written by people and reviewed). |
| `cg-scan-sources-load`: Writes this lineage: the outside tools, their elements and options, the kinds of fact they feed, the builds' and profiles' limits, and these stages. | `BUILT_WITH`, `BuildOption`, `FEEDS`, `FactKind`, `HAS_OPTION`, `LIMITS`, `MAKES`, `OFFERS`, `PARSED_WITH`, `ParseTool`, `Stage`, `TAKES`, `ToolElement`, `ToolOption`, `USES_TOOL` | Run | - | The scan-sources records, this file, the two schemas and the project profiles. |
| `cg-findings`: Runs open-source analyzers (ruff over Python, clang-tidy over C++ with the project's own checks) and writes what they report as Findings, tied to files, functions and rules, with what is new, unchanged or fixed since the scans before (kept in a ledger of its own). | `FOUND_IN`, `FOUND_IN`, `FOUND_IN`, `Finding`, `OF_RULE`, `Rule` | File, Function, PyFunc, Run | ruff, clang-tidy | The project's checkout (sources, compile database, its ruff and clang-tidy configuration) and the findings ledger (~/.local/share/codegraph/findings). |

## What each build leaves out

### freecad

- `cpp.skip_tu` (chosen, /3rdParty/): Whole translation units at these paths are not parsed.
- `cpp.skip_tu_names` (chosen, qrc_, moc_, mocs_compilation.cpp): These translation units (generated code) are not parsed.
- `cpp.exclude` (chosen, /3rdParty/): Code at these paths is not parsed as the project's own: calls into it become external symbols.
- `python.exclude` (chosen, src/3rdParty/): Python files at these paths are not parsed.
- `CMAKE_BUILD_TYPE` (chosen, Release): Code under #ifndef NDEBUG (debug checks, some asserts) is not parsed; a Debug configuration would show it.
- `BUILD_DESIGNER_PLUGIN, BUILD_JTREADER, BUILD_TEMPLATE, BUILD_TRACY_FRAME_PROFILER` (unreviewed, OFF (default)): Their sources are not in the database, so not in the graph; every other BUILD_* module is ON.
- `ENABLE_DEVELOPER_TESTS, BUILD_TEST` (chosen, ON (from the preset)): The tests are parsed (profile cpp.project_dirs includes tests), so questions about which tests cover a function can be answered.
- `FREECAD_USE_EXTERNAL_SMESH` (unreviewed, ON (from the preset)): SMESH is not compiled, so calls into it are external symbols either way (3rdParty is skipped).
- `FREECAD_USE_PCH` (unreviewed, OFF (from the preset)): With precompiled headers each entry would also load a .pch built by the compiler; not tried with libclang.

### linuxcnc

- `cpp.skip_tu_names` (chosen, qrc_, moc_): These translation units (generated code) are not parsed.
- `--with-realtime=uspace` (chosen, uspace): Kernel-module variants of the real-time code are not parsed.
- `--disable-check-runtime-deps` (chosen, disabled): Changes nothing that is compiled.

### openscad

- `cpp.skip_tu` (chosen, /submodules/): Whole translation units at these paths are not parsed.
- `cpp.skip_tu_names` (chosen, qrc_, moc_, mocs_compilation.cpp): These translation units (generated code) are not parsed.
- `cpp.exclude` (chosen, /submodules/): Code at these paths is not parsed as the project's own: calls into it become external symbols.
- `EXPERIMENTAL` (chosen, ON): Their code is in the graph; OpenSCAD's own releases are built without it.
- `ENABLE_TESTS` (chosen, OFF): Its C++ test code is not parsed.
- `ENABLE_PYTHON` (unreviewed, OFF (default)): Its sources are not in the database, so not in the graph.
- `ENABLE_HIDAPI, ENABLE_SPNAV, ENABLE_GAMEPAD, ENABLE_CAIRO` (declined, AUTO (default))
