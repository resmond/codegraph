# Querying the graph: schema guide

Read this before writing Cypher against codegraph's database. It lists the names that exist, the
direction of every relationship, and the mistakes that cost time so far (docs/graph-gaps.md).
Full definitions: `packages/schema/linkml/code_analysis.yaml` (facts) and
`packages/freecad-types/linkml/freecad_types.yaml` (FreeCAD types); `tests/` keeps this page's
names in line with them.

## Five rules
1. **Filter the anchor node by project.** Several projects share the database (`freecad`,
   `openscad`, `nodegraphqt`, `linuxcnc`, `graphkit-core`); `c:@S@Polygon` or `src/main.cpp` can exist in two of them, and so
   can an external stub (`QWidget::setVisible` exists once per project that calls it). Start
   from `{project: 'freecad'}` (or the one you mean); nodes reached over relationships are then
   the same project's. **These have no `project`; filtering them by it finds nothing:**
   FreeCAD's types (`:DocumentObjectType` and the others with `type_name`), `:Workbench`,
   `:Endpoint`, `:Boundary`.
2. **An unknown property returns nothing, not an error.** `s.qualified_name` silently matches
   nothing - the property is `qname`. If a query returns no rows, check names and directions
   below before concluding that something does not exist.
3. **Relationships have a direction.** `CALLS` points from caller to callee, `OVERRIDES` and
   `INHERITS` from the derived to the base. Use `-[...]->` the right way, or `-[...]-` only on
   purpose.
4. **Bound every query** (`LIMIT`, a project, a module prefix): the FreeCAD project alone has
   about 180,000 symbols and 430,000 calls.
5. **Prefer a starter query** (`queries/starter/`) and adapt it; they are checked by
   `cg-check-queries`.

## Where to start
**C++ and Python have different labels, and their names are kept differently.** `:Function`,
`:Class` and `:Field` are C++ only. Python is `:PyFunc`, `:PyClass`, `:PyField`, `:PyModule`: they have
`id` and `name`, never `qname`.

| The question names | Start from |
|---|---|
| a C++ function or class | `:Function` / `:Class` by `qname` (`App::Document::recompute`), or by `name` |
| a Python function, method or class | `:PyFunc` / `:PyClass` by `name`, with `file ENDS WITH '/x.py'` or `id ENDS WITH '.module.name'`: `id` begins at the source folder (`Mod.Draft.draftutils.utils.type_check`), not at the name Python imports |
| a Python function **written in C++** (`Part.makeLine`, `shape.common`) | `:Endpoint {scheme: 'py'}` by `key` (`Part.makeLine`, `Part.Shape.common`: module, type, member). Python that uses it: `[:USES]`, lines in `evidence`. C++ that runs for it: `[:IMPLEMENTS]`, without `wrapper: true`. `CALLS` never leads there |
| a FreeCAD object type (`Part::Torus`) | `:DocumentObjectType` by `type_name`; a module's types by `type_name STARTS WITH 'Part::'` |

- **Line numbers.** `sites` and `evidence` are lists of `file:line:col`: `UNWIND` them for the lines of
  a call or use. `file` and `line` of the caller say where the caller begins, not where it calls.
- **Declared or defined.** `file`/`line` of a C++ function is its definition, usually in a `.cpp`. Where it
  is *declared* (the header) is in `locs`: `UNWIND coalesce(f.locs, [f.file + ':' + f.line]) AS l`, then
  keep the header lines.
- **Base classes.** C++: `[:INHERITS]`, `[:INHERITS*1..6]` for all levels. Python: the list `bases` on
  `:PyClass`, as written in the source (`QtWidgets.QDialog`): `any(b IN c.bases WHERE b ENDS WITH
  'QDialog')`. A class's name says nothing certain about its base.
- **All ancestors of a FreeCAD type** need `[:DERIVES_FROM*1..12]`; one step gives the parent only.
- **A property's name is on the relationship**, not on the node: `(t)-[p:DECLARES_PROPERTY]->()`, `p.name`.
- **Generated files** (`build/...`, `generated: true`) are in the graph: keep `path STARTS WITH 'src/'` when
  the question is about files people write.

## Identity
| Property | On | Meaning |
|---|---|---|
| `uid` | every fact node | `<project>:<key>` - unique across projects; the loader's key |
| `project` | every fact node | `freecad`, `openscad`, `nodegraphqt`, `linuxcnc`, `graphkit-core` |
| `usr` | `:Symbol` | libclang USR, stable across runs; unique within a project |
| `qname` | `:Symbol` except `:External` | qualified name, e.g. `App::Document::recompute` (not unique: overloads share it) |
| `name` | `:Symbol`, `:PyClass`, `:PyFunc`, `:Module` | short name - except on `:External`, where it is usually the qualified name (`QWidget::setVisible`); match an external by `usr` (e.g. `usr STARTS WITH 'c:@S@QWidget@F@setVisible'`) |
| `path` | `:File` | path relative to the checkout, e.g. `src/App/Document.cpp`; absolute only for files outside it (`external: true`) |
| `id` | `:PyModule`, `:PyClass`, `:PyFunc`, `:PyExternal`, `:Run` | dotted Python name from the file path (e.g. module `App.FreeCADInit`, class `App.FreeCADInit.PathPriority`); run id |
| `type_name` | `:DocumentObjectType`, `:ExtensionType`, `:ViewProviderType`, `:PropertyType` | FreeCAD type name, e.g. `PartDesign::Pad`; these nodes have **no** `project` (FreeCAD only) |

## Nodes
| Label | Useful properties |
|---|---|
| `:Symbol` + one of `:Function` `:Class` `:Field` `:Variable` `:Type` `:Enum` `:Namespace` | `kind` (libclang cursor kind, e.g. `CXX_METHOD`, `CONSTRUCTOR`, `CLASS_DECL`), `file`/`line`/`end` (the preferred location: a definition if there is one; always set), `locs` (only when the symbol was seen in more than one place: every `file:line`, e.g. declaration and definition; **null** otherwise - about 40% of functions), `def` (true when `file:line` is a definition), `access`, `test` (in test code), `sig` and `cc` (complexity) and `lines` on `:Function`, `type` on `:Field`/`:Variable` |
| `:Symbol:External` | a call, type or base target outside the project (Qt, OpenCASCADE, std, Boost): only `usr`, `name` (usually qualified), `external` - **no `qname`, no `kind`, no `file`** |
| `:File` | `path`, `module`, `lang`, `test`, `generated`, `external`, `tu` (is a translation unit), git: `commits`, `authors`, `top_authors`, `added`, `deleted`, `first`, `last`; from `cg-structure` (FreeCAD, after each load; on source files under `src/`): `unit` (the file with its header, e.g. `src/App/Document`), `users` (units that use it), `users_outside` (those in other modules), `unit_lines`, `cluster`. These belong to the unit and repeat on each of its files: `WITH DISTINCT f.unit` before counting |
| `:Cluster` | files of one module that belong together, by their links (`cg-structure`): `id` (`Mod/Part#1`; **numbered anew at every load, never store one**), `module`, `size`, `top` (five most used units), `stability` (of the module: below about 0.7 the groups are not parts of it). Join on `File.cluster = Cluster.id` within a project; there is no relationship |
| `:Finding` | a result of an open-source analyzer (`cg-findings`, every night after the loads; brief 2026-12-17-open-source-analysis-base): `uid` (`<project>:finding:<fingerprint>`), `tool` (`ruff`, `clang-tidy`), `rule`, `file`, `line`/`end`/`col`, `level`, `message`, `tags` (`bug`, `security`, `performance`, `complexity`, `modernize`, `style`, `build`), `state` (`new` on the scan that first saw it, `unchanged`, `fixed`: gone from a file the last scan read, kept a week), `first_seen`/`last_seen`/`fixed_on` (dates), `standing` (`found`: nobody has reviewed it). ruff reads every Python file each night; clang-tidy (FreeCAD's own `.clang-tidy`) reads changed files plus a rotating share, so a C++ file's findings can be a few nights old: `last_seen` says when |
| `:Rule` | an analyzer's rule: `uid` (`rule:<tool>:<id>`), `tool`, `id`, `tags`; **no `project`** |
| `:Module` | `name` - a workbench or area (FreeCAD: `Mod/PartDesign`, `App`, `Gui`, ...) |
| `:PyModule`, `:PyClass`, `:PyFunc`, `:PyExternal` | Python: `id`, `file`, `line`; `bases` on `:PyClass` is a list property, not edges; `args`, `decorators`, `method`, `cc` on `:PyFunc`; `test` on `:PyClass` and `:PyFunc` (schema 0.5) |
| `:PyField` | a Python class's attribute (schema 0.7): `id` = `<class id>.<name>`, `name`, `cls`; set through `self`/`cls` in the class's methods or assigned in its body (dataclass fields too), on the most basic project class that sets it; methods and properties are not fields |
| `:BasicBlock` | control flow: Python (schema 0.6, for projects whose profile sets `[flow] load = true`: graphkit-core, NodeGraphQt, FreeCAD) and C++ (0.7, for functions in files under the profile's `[flow] cpp_paths`; `fn` is the function's USR): `id` = `<function id>#<key>`, `fn` (the `:PyFunc` id), `key` (a structural path such as `body.1.orelse.0`, stable when code further down changes; `entry` and `exit` are the function's two ends), `kind` (`entry`, `exit`, `code`, `loop`, `handler`, `with`), `line`/`end`, `stmts`, `idom` (the id of the block every path from entry passes through just before this one), `doms` (keys of all blocks every path from entry to here passes: always before), `pdoms` (keys of all blocks every normal path from here to the exit passes: always after), `every_path` (true when every normal run of the function passes through it; raising exits do not count), `every_valid_path` (the same, with argument-check returns not counted either: the function doing its job), `every_exit` (also counting raising exits), `reachable` |
| `:Run` | one per project: `rev` (the indexed revision), `loaded`, `parsed`, counts `n_*` |
| `:DocumentObjectType` `:ExtensionType` `:ViewProviderType` `:PropertyType` | FreeCAD's type system (lifted): `type_name`, `origin` (`cpp`/`python`), `abstract`, `python_base` |
| `:Workbench` | **no `project`**; `name`, `menu_text`, `module`, `gui_class_name` |
| `:Boundary` | a place where code crosses languages or programs (`docs/boundaries.md`): `id` (e.g. `freecad-python-cpp`), `title`, `mechanisms`, `description`; rebuilt by `cg-lift-boundaries` after the loads |
| `:Endpoint` | a key both sides name, e.g. `ep:py:Part.Shape.fuse`: `uid` (`ep:<scheme>:<key>`), `scheme` (`py`), `key`, `endpoint_kind` (`type`, `method`, `attribute`, `module`, `function`; `format-node`, `format-param` for schemes `csg-node`, `csg-param`; `property` for `fc-prop`, a FreeCAD property name; `method` for `py-callback`, a Python method that C++ calls by name); **no `project`** (like the FreeCAD type nodes) |
| `:Annotation:TracePoint` | a named place inside a function (schema 0.6), a file in `annotations/trace-points/`: `address` (`<function id>#<name>`), `name`, `key` (the `:PyFunc` id), `project`, `note`, `watch` (list), `status` (`active`/`retired`), `anchor_file`/`anchor_line`/`anchor_quote`; `orphan: true` when no block of the function holds the line |
| `:Annotation:RefactorProposal` | reviewed proposals: `key` (the target's usr), `proposal`, `status`, `reviewer`, `rationale`, `anchor_file`, `anchor_line` |

Ignore labels starting with `Kg` and `_Neodash`: other tools' data, not codegraph's.

**Lineage** (`cg-scan-sources load`, after the loads; `scan-sources/lineage.md` is the same as a page):
where each kind of fact comes from. These nodes carry no `project` and are replaced whole each night.

| Label | Useful properties |
|---|---|
| `:FactKind` | `id` (`code:calls`), `neo4j` (the label or relationship type), `domain` and `range` (the labels at a relationship's ends: **a relationship type alone is not a kind**, CALLS is `code:calls` from a C++ `Function` and `code:py_calls` from a `PyFunc`), `fed` (false: made by codegraph's own stages) |
| `:ToolElement` | what an outside tool gives back and we consume: `tool`, `name` (`CALL_EXPR`), `doc` (the upstream's meaning), `use` |
| `:ParseTool` | `id` (`libclang`, `python-ast`, `git`, `compile-database`), `version` |
| `:ToolOption` | what a tool offers to set: `status` (`chosen`, `declined`, `unreviewed`), `ours`, `note` |
| `:BuildOption` | a project's configure choice (stream build record) or a skip from its profile (`cpp.skip_tu`, `cpp.skip_tu_names`, `cpp.exclude`, `python.exclude`; `producer` is then the profile): `project`, `name`, `status`, `ours`, `note` (what it leaves out, e.g. code under `#ifndef NDEBUG`, or 3rdParty units) |
| `:Stage` | one of codegraph's own stages (`scan-sources/stages.yaml`): `id` (the command), `title`, `does`, `other_inputs`; `MAKES` and `TAKES` kinds of fact, `USES_TOOL` outside tools. With it, every kind of fact in the two schemas, the FreeCAD types included, has lineage (a test) |

Links: `(:ParseTool)-[:OFFERS]->(:ToolElement)-[:FEEDS]->(:FactKind)`, `(:ParseTool)-[:HAS_OPTION]->(:ToolOption)`,
`(:Stage)-[:MAKES|TAKES]->(:FactKind)`, `(:Stage)-[:USES_TOOL]->(:ParseTool)`,
`(:Run)-[:PARSED_WITH]->(:ParseTool)`, `(:Run)-[:BUILT_WITH]->(:BuildOption)-[:LIMITS]->(:ParseTool)` (the tools whose
input the option narrows: `cpp.*` skips and configure options libclang and the compile database, `python.exclude` Python ast).

```cypher
// where FreeCAD's C++ CALLS links come from, and what its build leaves out
MATCH (k:FactKind {neo4j: 'CALLS', domain: 'Function'})<-[:FEEDS]-(e:ToolElement)<-[:OFFERS]-(t:ParseTool)
RETURN t.id, t.version, e.name, e.doc
// MATCH (:Run {project: 'freecad'})-[:BUILT_WITH]->(b:BuildOption) WHERE b.note IS NOT NULL RETURN b.name, b.note
```

## Relationships (direction as written)
| Relationship | From -> to | Properties |
|---|---|---|
| `[:CALLS]` | C++: `:Function` -> `:Symbol` (callee) - about two thirds of FreeCAD's calls go to `:External` stubs (Qt, std, ...), which have no `qname`: match the callee as `:Function` to stay inside the project. Python (schema 0.5): `:PyFunc` / `:PyClass` / `:PyModule` -> the `:PyFunc` / `:PyClass` / `:PyModule` called, **only for calls that resolve inside the project**. Calls into FreeCAD's C++ modules (`FreeCAD.Vector`, `Part.makeBox`), PySide or the standard library, and calls by attribute name alone (`obj.recompute()`), are not edges: they are the boundary work in `docs/boundaries.md` | `n` (call count), `sites` (list of `file:line:col`); Python also `tier`: `local`, `import`, `self` |
| `[:OVERRIDES]` | overriding `:Function` -> overridden `:Function` (one step; use `*1..6` for chains) | - |
| `[:REFERENCES]` | `:Function` or `:Variable` -> `:Function` it names **without calling** it: callbacks, `&Class::method` passed to a registration call, function-pointer tables (`PyMethodDef` -> the C function). Schema 0.5: runs before it have none | `n`, `sites` (as on `CALLS`) |
| `[:WRITES]` | C++ (schema 0.7): `:Function` -> `:Field` or a namespace- or class-scope `:Variable` of the project its body writes. Python: `:PyFunc` (or a `:PyClass` body) -> `:PyField`; with flow, also `:BasicBlock` -> the field it writes (C++ and Python; `lines`, `ops`), which `cg-writers-between` and query 44 use to keep only the writes inside a chop | `ops`: C++ `assign` (`=`, `operator=`), `compound` (`+=` ...), `incdec`, `init` (member initialiser), `call` (a non-const method on a field held by value: `_list.push_back(x)`), `item` (`_list[i] = x`), `part` (`in.x = 2` is a `part` write of `in`); Python `assign`, `augment`, `del`, `item` (`self.x[k] = v`), `call` (`self.x.append(v)`, by method name), `define` (class body). C++ `n`, `sites`; Python `n`, `lines` |
| `[:READS]` | the same ends as `WRITES`: every other use of the field or variable. A write through a pointer field (`_pcLink->touch()`) is a read of the field | C++ `n`, `sites`; Python `n`, `lines` |
| `[:INHERITS]` | derived `:Class` -> base (`:Class`, `:External` for Qt and other libraries, or a `:Type` alias) | `access` |
| `[:USES_TYPE]` | `:Symbol` -> type `:Symbol` it uses | - |
| `[:CONTAINS]` | `:Module` -> `:File`; `:Class` -> member (`:Function`, `:Field`, `:Variable`, nested `:Class`, `:Type`); `:Namespace` -> `:Class`/`:Function`; `:PyModule` -> `:PyClass`/`:PyFunc`, `:PyClass` -> `:PyFunc`, `:PyFunc` -> nested `:PyFunc`; `:PyFunc` -> its `:BasicBlock`s (schema 0.6) | - |
| `[:NEXT]` | `:BasicBlock` -> the block control can go to next, within one function | `kind`: `fall`, `true`/`false` (an `if` or `while` test), `loop`/`done` (a `for` header), `back`, `break`, `continue`, `return`, `raise` (C++: also `return NULL` from a `PyObject*` function, the Python C API's way to raise), `guard` (a `return` from an argument check at the top: `if (!obj) return;`), `except` (into a handler), `case`/`nomatch`, `goto` |
| `[:INTO]` | `:BasicBlock` holding a call -> the `entry` block of the function called (Python: a class call goes to its `__init__`; only calls that resolve, as on Python `CALLS`. C++: the `CALLS` target, from the call sites; a virtual call goes to the method named, not its overriders) | `lines` (the call lines in the block) |
| `[:DECLARED_IN]` | `:Symbol` -> `:File`; `:PyModule` -> `:File` | - |
| `[:INCLUDES]` | `:File` -> included `:File` | - |
| `[:CO_CHANGED]` | `:File` -> `:File` changed in the same commits | `n` (commits) |
| `[:IMPORTS]` | `:PyModule` -> `:PyModule`/`:PyExternal` | `how` (`exact`/`suffix`/`external`), `names` |
| `[:DERIVES_FROM]` | FreeCAD type -> parent type of the same kind | - |
| `[:HAS_EXTENSION]` | object or view-provider type -> `:ExtensionType` | - |
| `[:DECLARES_PROPERTY]` | type -> `:PropertyType` | `name`, `group`, `doc`, `origin`, `field_in` |
| `[:HAS_VIEW_PROVIDER]` | `:DocumentObjectType` -> `:ViewProviderType` | `inherited`, `conditional` |
| `[:IMPLEMENTED_BY]` | FreeCAD type or `:Workbench` -> implementing `:Class`/`:Type`/`:PyClass` | - |
| `[:CREATES]` | `:Function`, `:PyFunc` or `:PyModule` -> `:DocumentObjectType` it makes an object of, by the type's name | `how`: `literal` (`addObject("Part::Box")`), `template` (C++ `addObject<Part::Box>`), `command` (Python source in a string, C++ or Python; whether it is run is not checked); `n`, `sites`. A name held in a variable or put in by a format is not seen. Python features are created as their `*Python` base |
| `[:BASED_ON]` | Python feature type -> its `*Python` base type | - |
| `[:PROVIDES_TYPE]` | `:Workbench` -> `:DocumentObjectType` | - |
| `[:GUI_CLASS]` | `:Workbench` -> its C++ `Gui::Workbench` subclass | - |
| `[:HAS_ENDPOINT]` | `:Boundary` -> `:Endpoint` | - |
| `[:DECLARES]` | `:File` (a generated table, a `.pyi` stub), `:Symbol` (a PyCXX module constructor) or `:Class` (an OpenSCAD node class, for its CSG name and parameters) -> `:Endpoint` it names | `mechanism`, `evidence` (`file:line`), `trust`, `derived_by` |
| `[:IMPLEMENTS]` | `:Function` (or a `:Field`, for a `PyMemberDef`; a `:PyFunc` method, for a `py-callback` endpoint) -> `:Endpoint` it runs for | as `DECLARES`, plus `role` (`call`/`get`/`set`), `wrapper` (true on generated `staticCallback_*`: skip them to reach the hand-written `XxxPy::m`), `path` |
| `[:USES]` | `:PyFunc` / `:PyClass` / `:PyModule` -> `:Endpoint` it calls (`role: calls`); `:Function` or `:PyFunc` -> a format node or parameter it writes (`emits`) or reads (`parses`), e.g. `CylinderNode::toString` and `importCSG.p_cylinder_action` -> `ep:csg-node:cylinder` | `role`, `params` and `creates` (FreeCAD types made, join `:DocumentObjectType.type_name`) on format links, `n`, `evidence` (`file:line:col`, max 20), `trust`: `exact` (a resolved import) or `pattern` (by attribute name; `candidates` = how many endpoints share it, at most 3; `py_candidates` = how many of the project's own Python methods share it too: `0` is the precise subset). Names of Python's built-in, Qt-signal and logging methods (`get`, `connect`, `debug`) are never linked by name. Also C++ `:Symbol` -> `py-callback` endpoint: a method C++ calls by name on a Python object (`gcode.canon.straight_feed`), `IMPLEMENTS`-ed (pattern) by the `:PyFunc` methods of that name |
| `[:GENERATES]` | `.pyi` `:File` -> the generated `*Py.cpp` `:File` | `derived_by` |
| `[:AT]` | `:TracePoint` -> the `:BasicBlock` holding its anchor line (the smallest, if blocks nest) | - |
| `[:FOUND_IN]` | `:Finding` -> its `:File`, and -> the smallest `:Function` definition or `:PyFunc` around it (only when the checkout was at the revision the graph holds; otherwise the file only) | - |
| `[:OF_RULE]` | `:Finding` -> its `:Rule` | - |
| `[:PROPOSAL_TARGETS]` | `:RefactorProposal` -> `:Symbol` | - |

**`since` and `since_day`** (`cg-history`, FreeCAD and OpenSCAD from 2026-12-01) are on nodes and on
the links `CALLS`, `INCLUDES`, `INHERITS`, `OVERRIDES`, `REFERENCES`, `READS`, `WRITES`, `USES_TYPE` and
`IMPORTS` that came after the record began: `since` is the commit, or `<old>..<new>` when one of several
commits between two runs began the fact; `since_day` its date (for a range, the newest candidate's).
**No `since` means that no date is known**, usually because the fact was there when the record
began; never read it as "old" in a count without saying so. What is no longer there is not in the
graph: ask `uv run cg-when`.

## Patterns
```cypher
// a function by name (overloads: several rows)
MATCH (f:Function {project: 'freecad', qname: 'App::Document::recompute'}) RETURN f.usr, f.file, f.line

// callers, with counts; call sites as file:line:col
MATCH (c:Function)-[r:CALLS]->(f:Function {project: 'freecad', qname: $q})
RETURN c.qname, r.n, r.sites LIMIT 50

// everything that overrides a virtual method, at any depth
MATCH (o:Function)-[:OVERRIDES*1..6]->(m:Function {project: 'freecad', qname: $q}) RETURN DISTINCT o.qname

// members of a class
MATCH (c:Class {project: 'freecad', qname: $q})-[:CONTAINS]->(m:Symbol) RETURN labels(m), m.name

// symbols of one module: by file, or by any other location (locs may be null)
MATCH (s:Symbol {project: 'freecad'})
WHERE s.file STARTS WITH 'src/Mod/Material/'
   OR any(l IN coalesce(s.locs, []) WHERE l STARTS WITH 'src/Mod/Material/')
RETURN s.qname LIMIT 50

// an outside (library) function and its callers in one project
MATCH (f:Function {project: 'freecad'})-[:CALLS]->(x:External {project: 'freecad'})
WHERE x.usr STARTS WITH 'c:@S@QWidget@F@setVisible'
RETURN count(DISTINCT f) AS callers

// control flow (schema 0.6): blocks of one function in order, and where each can go
MATCH (f:PyFunc {project: 'graphkit-core', id: $fn})-[:CONTAINS]->(b:BasicBlock)
OPTIONAL MATCH (b)-[n:NEXT]->(c:BasicBlock)
RETURN b.key, b.line, b.end, b.every_path, collect(n.kind + ' ' + c.key) AS next ORDER BY b.line

// on every valid path, one of these calls? (a path that avoids them is the counterexample)
MATCH (entry:BasicBlock {project: 'graphkit-core', fn: $fn, key: 'entry'}), (exit:BasicBlock {project: 'graphkit-core', fn: $fn, key: 'exit'})
OPTIONAL MATCH (b:BasicBlock {fn: $fn})-[:INTO]->(e:BasicBlock {key: 'entry'}) WHERE e.fn IN $calls
WITH entry, exit, collect(b) AS doing
OPTIONAL MATCH p = SHORTEST 1 (entry) ((x)-[n:NEXT WHERE NOT n.kind IN ['raise', 'guard']]->(y) WHERE NOT y IN doing)+ (exit)
RETURN p IS NULL AS on_every_valid_path

// which revision is loaded
MATCH (r:Run {project: 'freecad'}) RETURN r.rev, r.loaded

// since when: dated facts only (queries 41 and 42)
MATCH (a:Function {project: 'freecad'})-[r:CALLS]->(b:Function) WHERE r.since_day >= '2026-12-01'
RETURN a.qname, b.qname, r.since, r.since_day LIMIT 50
```

## Counting
- Overloads (and the constructors of a class) share a `qname`: count distinct `usr` for "methods",
  distinct `qname` for "method names", and say which one you report.
- `CALLS` is one edge per caller and callee; `n` counts the calls within that caller.
- `test: true` (on `:Function`, `:File`, and from schema 0.5 `:PyFunc` and `:PyClass`) means "in test code": test cases, but also fixtures
  and helpers (`SetUp`, test-helper classes). FreeCAD's gtest cases are `*_Test::TestBody`;
  filter on that when the question is about test cases only.
- "Which tests cover this function?": `uv run cg-tests-for <name>` (or `--diff A..B`) rather than a
  variable-length `CALLS` pattern. Nearly every test reaches nearly everything through a few
  busy functions; the tool ranks by how specific the path is, crosses between Python and C++,
  and prints the commands that run the tests. Query 36 is the plain-Cypher short version.
  It ranks likely tests, it does not prove coverage. Checked on 2026-12-11 by running the suggested
  tests under a debugger (freecad, bee2c38680): of 104 sampled functions that had an answer, one
  of the top three tests entered the function for 61 (59%; three random tests: 10%). By trust word:
  `sure` 75%, `typed` 68%, `by name` 35%, `likely` 18%; by cost: under 3, 95%; 3 to 6, 56%; over 6,
  33%. Left out: 272 of the 400 functions drawn, for which the tool found no test, and 23 the
  debugger could not observe (the compiler folds them into their callers).

## Known limits
- Methods declared by a macro (`PROPERTY_HEADER_WITH_OVERRIDE`, Qt's `Q_OBJECT`, ...) are
  `:Function` nodes whose `locs` point at the macro line.
- A run's `rev` is the revision of the whole run; re-parsed subsets are not tracked per file
  (graph-gaps 2026-11-30).
- Python `CALLS` (schema 0.5) cover about a tenth of FreeCAD's Python calls: on bee2c38680,
  local 99% resolved, import 30%, self 49%, and 2.9k of the 273k calls made by attribute name
  (tier `typed`: the object is known to be of a project class; most of the others are calls on
  FreeCAD, Qt and built-in objects). A `typed` edge names the method of the known class; a
  subclass's override may run instead. No edge from a Python function is not proof that it calls nothing in C++ or through an
  object. Framework dispatch (PLY grammar rules, Qt signals, command registration) has no edges.
- Python control flow (schema 0.6) is per statement: `and`/`or`, conditional expressions and
  comprehensions do not branch; `assert`, and exceptions raised outside a `try`, are not edges;
  a `with` block is assumed not to swallow exceptions; a `return` or `break` inside `try` goes
  straight out, not through `finally`; `yield` is not a branch. `INTO` has the same reach as
  Python `CALLS`.
- C++ control flow (schema 0.7) is built from statement cursors: `&&`, `||` and `?:` do not
  branch; only a `throw` statement raises (not the calls that throw); `abort()` and
  `[[noreturn]]` calls fall through; macros that hide control flow (`Q_ASSERT`, `PY_TRY`) are
  one statement. A constructor's written initializer list is one block, `init`, before the body;
  calls in default arguments belong to no block. When two files define the same USR (`main`),
  only the definition the symbol points at has blocks. "On every path" for a set of calls: use the cut (query 31), not one block's
  flag, when the calls sit in different branches.
- Field writes and reads (schema 0.7) are syntactic. C++: a non-const method called on a field
  counts as a write even if it changes nothing; writes through references or pointers to a
  field (`auto& l = _list; l.push_back(x)`) are not seen; template code is seen only where
  libclang resolves the member. Python: `self` / `cls` only (and class bodies); a field set
  from outside its class (`obj.x = 1`) is not linked; mutation by method is guessed from the
  method name (`append`, `update`, `pop` ...).
