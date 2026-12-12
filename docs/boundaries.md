# Boundaries: where one region of a code base hands over to another

Started 2026-12-11. This catalogue records how code crosses from one region to another: between
languages, between programs, between our projects, and between a project and libraries we do
not parse. Most questions that the graph answers badly cross such a boundary: the importCSG
entries of 2026-12-07 in [graph-gaps.md](graph-gaps.md), the Python half of the dependency-graph
pilot (`experiments/llm-pilot-dag/`), and Coin3D, which shows up only as nameless `External`
stubs.

**Status (2026-12-11): boundaries A, B and C are lifted** (C on a scratch run: LinuxCNC's
first load is tonight's night run). `cg-lift-boundaries`
(`packages/boundaries`) writes `:Boundary`, `:Endpoint`, `DECLARES`, `IMPLEMENTS`, `USES` and
`GENERATES` for FreeCAD's Python/C++ boundary (§3, "The lift") and for the CSG format between
FreeCAD and OpenSCAD (§4, "The lift") and for LinuxCNC's Python and C/C++ (§5, "The lift"). The night run runs it after the
loads. `:BuildTarget`, `BUILT_FROM`, `LINKS` and `MATCHES` are still `planned` in the schema.
What each extractor reads today: [extraction-tools.md](extraction-tools.md).

## 1. The mechanisms

Each boundary is built from one or more of these mechanisms. Most of them are a **join on a
key**: both sides name the same string or symbol. Deterministic extraction can collect both
sides of such a join. Reasoning is left for keys built at run time and for describing what a
boundary promises.

| # | Mechanism | Join key | Examples |
|---|---|---|---|
| 1 | Binding tables | the Python name, mapped to a native function | FreeCAD `.pyi` + `*PyImp.cpp`, PyCXX `add_*_method`; CPython `PyMethodDef`; Boost.Python; pivy |
| 2 | Code passed as strings | Python source inside a C++ string literal | FreeCAD `doCommand`, `FCMD_*_CMD`, `Base::Interpreter().runString` |
| 3 | Registries keyed by name | a string id | FreeCAD type, command and view-provider names, proxy methods called by name; HAL pin names; NML message types |
| 4 | Libraries we do not parse | a symbol's USR | Coin3D, OpenCASCADE, Qt |
| 5 | Process and file-format boundaries | an element of the format, a command-line option | FreeCAD runs `openscad` and reads CSG text; `.hal` and INI files |
| 6 | Events and callbacks | a member-function pointer, a signal name | Qt signals and slots, boost signals between App and Gui, HAL functions |
| 7 | Link-time polymorphism | the same C symbol, defined once per program | LinuxCNC's canonical machining interface (§5) |

## 2. The graph model (accepted 2026-12-11; in `code_analysis.yaml`)

### 2.1 What the standards already define

Checked on 2026-12-11 against `scip.proto`, the LSIF 0.6.0 specification, Kythe's schema page
and SPDX 3.0.1's `RelationshipType`.

| Our need | SCIP | LSIF | Kythe | SPDX 3.0 |
|---|---|---|---|---|
| A name in a namespace that both sides share | `Symbol` (scheme, package, descriptors) | `Moniker` (`scheme`, `identifier`, `unique`; `kind` export / import) | `VName`; the `named` edge | - |
| The providing side | `Definition` role, `is_implementation` | an export moniker | `defines/binding`, `defines` | - |
| The using side | `is_reference`, `ReadAccess` / `WriteAccess` / `Import` roles | an import moniker, `referenceLinks` | `ref`, `ref/call`, `ref/imports` | - |
| Generated code and its source | `Generated` role: a flag, no link | - | `generates` (source to output), `imputes` | `generates` |
| Which program a file is linked into | `Package` | `packageInformation` | `depends`, `exports` (process nodes) | `hasStaticLink`, `hasDynamicLink`, `contains` |

None of the four has a concept for a binding table or for crossing between languages. The
moniker idea (LSIF, and SCIP's symbol string) is the closest: one string key, exported on one
side and imported on the other, joined when both are loaded together. That is our endpoint.

### 2.2 The model

| Element | Kind | Key and properties | Maps to |
|---|---|---|---|
| `:Boundary` | node | `id` (e.g. `freecad-python-cpp`), `title`, `mechanisms`, `description` | added: no standard has it |
| `:Endpoint` | node | `uid` = `ep:<scheme>:<key>`, `scheme` (e.g. `py`, `csg-node`, `py-module`), `key`, `endpoint_kind`, `pattern`. No `project`: an endpoint can be shared by two projects, like the FreeCAD type nodes | specialised from the LSIF moniker and SCIP's symbol string |
| `:BuildTarget` | node | `uid`, `name`, `target_kind` (executable, shared library, Python extension), `project` | specialised from SPDX's software package |
| `HAS_ENDPOINT` | Boundary -> Endpoint | - | added |
| `DECLARES` | the declaring code or file -> Endpoint | link properties (below) | Kythe `defines/binding`; an export moniker |
| `IMPLEMENTS` | the code that runs -> Endpoint | link properties | SCIP `is_implementation`; Kythe `defines` |
| `USES` | the using code or file -> Endpoint | link properties, plus `role`: `calls`, `reads`, `writes`, `imports`, `emits`, `parses`, `runs` | SCIP `is_reference` and access roles; Kythe `ref`, `ref/call`; an import moniker |
| `MATCHES` | pattern Endpoint -> Endpoint | `rule`, `trust` | added |
| `GENERATES` | File -> File (source to generated) | `tool` (e.g. FreeCAD's bindings generator, `halcompile`) | Kythe `generates`; SPDX `generates` (same direction) |
| `BUILT_FROM` | BuildTarget -> File | - | SPDX `hasInput` (close) |
| `LINKS` | BuildTarget -> BuildTarget | `link`: `static` or `dynamic` | SPDX `hasStaticLink` / `hasDynamicLink` |

**Link properties** on `DECLARES`, `IMPLEMENTS` and `USES`:
- `mechanism`: one of §1's seven;
- `evidence`: a list of `file:line`, like `CALLS.sites`;
- `trust`: `exact`, `pattern` or `asserted`;
- `derived_by`: the extractor or job that made the link. This is PROV's `wasGeneratedBy`.

The evidence anchor becomes R27's Web Annotation shape once that is decided.

### 2.3 Example: one crossing

`Part.Shape.fuse`, called from importCSG. This is the real code at the loaded revision: the
stub is `TopoShape.pyi:246`, the implementation is `TopoShapePyImp.cpp:778`, and the call is
`importCSG.py:595` (`myfuse.Base.Shape.fuse(...)`).

```
(:File {path:'src/Mod/Part/App/TopoShape.pyi'})
  -[:DECLARES {mechanism:'binding-table', evidence:['src/Mod/Part/App/TopoShape.pyi:246']}]->
(:Endpoint {uid:'ep:py:Part.Shape.fuse', scheme:'py', key:'Part.Shape.fuse', endpoint_kind:'method'})
  <-[:IMPLEMENTS {mechanism:'binding-table', evidence:['src/Mod/Part/App/TopoShapePyImp.cpp:778']}]-
(:Function {qname:'Part::TopoShapePy::fuse'})

(:PyFunc {id:'Mod.OpenSCAD.importCSG.fuse'})
  -[:USES {role:'calls', trust:'pattern', evidence:['src/Mod/OpenSCAD/importCSG.py:595']}]->
(:Endpoint {uid:'ep:py:Part.Shape.fuse'})

(:Boundary {id:'freecad-python-cpp'})-[:HAS_ENDPOINT]->(:Endpoint {uid:'ep:py:Part.Shape.fuse'})
```

The use is `pattern` and not `exact`: `myfuse.Base.Shape` is typed only through the declared
type of the `Shape` property (`Part::PropertyPartShape`), not by Python itself.

### 2.4 Lifecycle

`cg-load` replaces one project's fact nodes. That deletes the links into endpoints, but not the
endpoints themselves, which belong to no project. A post-load step, the *boundary lift*, would
therefore rebuild all endpoints and their links after any load, from the facts of every loaded
project. This is the same pattern as the FreeCAD type lift. Boundary records (id, title,
mechanisms, the extractor for each scheme) would be data files in this repository, made from
§3-§5 of this page.

### 2.5 Open questions on this model

1. Should `IMPLEMENTS` and `DECLARES` be separate? A PyCXX table entry both declares and binds,
   while for the `.pyi` stubs the stub declares and the `*PyImp.cpp` method implements. The
   proposal keeps them separate, so that "where is it declared" and "what runs" are both one
   hop away.
2. Should key schemes be namespaced by project? The proposal says no for `py` (Python names are
   global per interpreter), and yes where a key is only unique inside a program, e.g.
   `linuxcnc:canon:STRAIGHT_FEED` together with a build target.
3. The canon merge (§5, mechanism 7) needs `BuildTarget` plus a definition-per-target link. The
   proposal leaves that link for open item 3.

## 3. A - FreeCAD: Python and C++

**Sides.** FreeCAD's C++ (`src/App`, `src/Gui`, `src/Mod/*/App|Gui`) and its Python
(workbenches, `Init*.py`, Python features, macros, tests).

**Python to C++ (mechanism 1).**
1. *Binding classes.* A `.pyi` stub with `@export(PythonName=, Twin=, Include=, Father...)` is
   the source; 240 of the 320 stubs have one. FreeCAD's generator (`src/Tools/bindings/`)
   writes `XxxPy.h` / `XxxPy.cpp` into the build tree. The methods are written by hand in
   `XxxPyImp.cpp`. For example, `def touch(...)` in `src/App/DocumentObject.pyi:116`
   is `DocumentObjectPy::touch(PyObject*)` in `DocumentObjectPyImp.cpp:175`, and the
   attribute `OutList` is `Py::List DocumentObjectPy::getOutList() const`. Endpoints:
   `py:<PythonName>.<member>`, implemented by the `*Py` method, which calls the twin class
   (`App::DocumentObject`).
2. *Module functions through PyCXX.* `Py::ExtensionModule<Module>("Part")` together with
   `add_varargs_method("makeBox", &Module::makeBox, ...)`: 526 calls to `add_*_method`.
   Endpoints: `py:Part.makeBox`, implemented by `Module::makeBox`.
3. *Python features.* Python classes attached as proxies to `*::FeaturePython` objects.
   C++ calls the proxy methods by name (`execute`, `onChanged`, ...) through
   `FeaturePythonImp`. That is mechanism 3, in the C++-to-Python direction.

**C++ to Python (mechanism 2).** The GUI's commands issue Python source as strings:
`doCommand` and `FCMD_*_CMD`, 1,863 uses. Those strings are Python. Where a string is a
literal or a simple format string, `ast` can parse it, and its calls join to the endpoints of
1-2.

**Extraction.**
- Read the stubs through FreeCAD's own bindings model (`src/Tools/bindings/model/typedModel.py`)
  rather than parsing `.pyi` files ourselves (ADR 0007). The methods in the `*PyImp.cpp`
  files are already `Function` symbols in the graph.
- PyCXX tables: an AST match on `add_*_method` calls (string argument plus member pointer). This
  needs references to member functions, the second blind spot in extraction-tools.md.
- Python's side needs Python calls (brief `2026-12-07-python-calls-and-self-describing-graph`).
  Receiver types come from `Final[...]` annotations in the stubs, from property types the lift
  already has (`DECLARES_PROPERTY`), and from `addObject("Type", ...)` return values.

**The lift (`cg-lift-boundaries`, 2026-12-11).** Rules in `packages/boundaries/.../rules.py`
(no database, unit-tested); the boundary itself is data in `boundaries.toml`.
1. *Endpoints from the generated tables.* `init` records of type `PyTypeObject` give the
   Python type name (`.tp_name = "Part.Shape"`) and its tables (`.tp_methods`, `.tp_getset`);
   each `PyMethodDef` row is a method endpoint, each `PyGetSetDef` row an attribute, each
   `PyMemberDef` row an attribute `IMPLEMENTS`-ed by the struct field it points at. A
   `<Last>ModulePy::Methods` table with a `<dotted>.module.pyi` stub gives module functions
   (`FreeCAD.newDocument`). The table row `DECLARES` the endpoint (from its `:File`).
2. *PyCXX.* `callarg` records: the string given to `Py::ExtensionModule<>`'s constructor names
   the module, and each `add_*_method("name", &Module::fn)` makes `py:<module>.<name>`, declared
   by the constructor and implemented by `fn`.
3. *Behind the wrappers.* The generated `staticCallback_<m>` is `IMPLEMENTS {wrapper: true}`;
   the hand-written `XxxPy::<m>` it calls gets its own `IMPLEMENTS`.
4. *Stubs.* Each class stub `<Name>.pyi` next to a generated `<Name>Py.cpp` `GENERATES` it,
   and its members `DECLARES` the endpoints with a line (`TopoShape.pyi:246`). The stub text is
   read with `git show` at the run's revision. *Deviation from the plan above:* the stubs are
   read with `ast`, not through FreeCAD's `typedModel.py`; the generated tables carry the
   binding facts, and the stubs only add the line. Moving to `typedModel.py` stays open.
5. *Python uses.* From the unresolved `pycall` records: an `import`-tier call whose target is
   an endpoint key is `USES {trust: exact}`; a call by attribute name (`shape.fuse(...)`) links
   to every endpoint of that name when there are at most 3 (`trust: pattern`, `candidates`).
   Names with more endpoints are counted, not linked.
6. *Properties* (`freecad.py`, with 7-9). A C++ member whose type is an `App::Property*` is an
   attribute of the Python object, so each property name is an endpoint `fc-prop:<name>`,
   `IMPLEMENTS`-ed by every member of that name. Members that start with `_` are left out.
7. *Python attribute uses.* From the `pyattr` records of objects other than `self`:
   `obj.Length = 5` and `x = obj.Shape` are `USES {role: writes | reads, trust: pattern}` of the
   property and of binding-table attributes of that name, with the same limit of 3.
8. *Python source in C++ strings.* The literal given to `doCommand`, `runCommand`, `runString`,
   `cmdAppObjectArgs` and their relatives is parsed with `ast` after each `%s` / `%d` becomes a
   placeholder. Its calls and attributes are `USES {mechanism: code-string}` from the C++
   function. The first steps of a command have known types (`App.getDocument('..')` is an
   `App.Document`), so those are `exact`; the rest are by name. Strings built at run time
   (streams, concatenation) have no literal and are counted in the notes.
9. *Proxies.* The names that C++ calls on a feature's Python proxy are the `FC_PY_ELEMENT` lists
   of `FeaturePython.h` and `ViewProviderFeaturePython.h`: endpoints
   `py-callback:App.FeaturePython.execute` and so on, used by the `...Imp` method that makes the
   call. A Python class is a proxy when it, or a project base, assigns some object's `Proxy`;
   its methods of those names implement the endpoints. Classes that could be either kind of
   proxy are linked to both as `pattern`.

10. *Receiver types* (`types.py`, on the general Python part in `codegraph_store/pytypes.py`). The Python extractor follows a receiver to where it comes from
    (`recv`: `doc = FreeCAD.newDocument(); box = doc.addObject("Part::Box")` makes `box`
    `FreeCAD.newDocument().addObject('Part::Box')`; also through `self.x`, loops, closures and
    what project functions return, `pyret`). The lift works out its type from facts both sides
    state: the stubs' annotations, the class named in `addObject`, the binding object each C++
    class's `getPyObject` constructs (which also gives the value of a property), the
    inheritance of both, and the arguments C++ passes to proxies. Then
    - the type has the member, its own or inherited: `trust: typed`, one endpoint;
    - only types derived from it have it: `pattern` among those;
    - the type is known and has no such member: no link (a property the Python code added);
    - the receiver is not known: by name, as before.
11. *Parameters* (`codegraph_store/pynames.py`). A parameter has the type that every call passes (the nearest
    common base of several), when all calls to the function can be seen. Calls are followed
    through re-exports (`Draft.make_line`), constructors, `self` calls and their overrides, and
    functions handed over as arguments (`mesh_from_existing(create_nodes, ...)`). A function is
    left out when it is called by name on an unknown object, through `*args`, or is given away as
    a callback. What cannot be seen are callers outside the project.
12. *Type names.* A type is called what `addType(&TopoShapeEdgePy::Type, module, "Edge")` calls it.
    The generated `tp_name` is `Part.TopoShape` for Part's Edge, Solid, Vertex and others alike,
    which used to merge them into one type.

On FreeCAD `bee2c38680` (2026-12-11, all translation units): 975 property names; 1,564 command
strings parsed, 353 built at run time, 8 not parsable; 366 proxy classes with 1,126 methods that
C++ calls. Calls: 12,730 exact, 199,948 typed (about 180k of them FEM test meshes' `addNode` and
the like), 25,063 by name. Attribute writes (records, one per function, base and name): 4,081
typed, 3,363 by name; reads: 8,409 typed, 14,540 by name.

*Checks against FreeCAD itself* (a local build):
- for every object type the Python code creates with a literal `addObject("...")`, an object was
  made and asked with `hasattr`: all 961 distinct members called `typed` exist, and all 300 said
  to be absent are absent;
- eleven headless test modules were run with a hook that compares each argument with the
  inferred parameter type: of 384 parameters the tests exercised (170 given by C++, 214 from
  callers), every FreeCAD object passed was of the inferred type. 13 parameters were also, or
  only, given Python stand-ins by the CAM tests (`_TestDressup`, `OpPrototype`).

Types reached through GUI code were not exercised.

Still open on this boundary: receivers that are instances of Python classes, elements of lists
built in Python, and command strings built with streams.

On the 7-TU dev run of FreeCAD `bee2c38680` (App, Base, Part bindings only): 349 endpoints;
`ep:py:Part.Shape.fuse` is declared by `TopoShapePy.cpp` and `TopoShape.pyi:246`, implemented
by `staticCallback_fuse` (wrapper) and `TopoShapePy::fuse`, and used by 57 Python functions,
`importCSG` among them. Most pattern links are real API (`recompute`, `addObject`,
`translate`); `recompute` is ambiguous between `App.Document` and `App.DocumentObject`
(`candidates: 2`). The full FreeCAD lift comes with the first schema-0.5 night run.

**First use (2026-12-11): which Python changes the dependency graph.** With the lift, the
dag-mutation question crosses this boundary as a graph query: Python `USES` a binding endpoint
whose C++ implementation reaches a mutation primitive (starter query 25; the static answer
for the C++ side scores 52/58 against the LLM pilot's reference: `experiments/static-dag/`).

**What reasoning adds.** It resolves receivers that are dynamic (`getattr`, objects passed in
from elsewhere), and narrows the `pattern` links to the right class. It also writes the
contract text for each binding class.

**Competency questions.**
- Which Python callers reach `App::DocumentObject::touch`?
- Which C++ does `importCSG.p_cylinder_action` end up in?
- Which binding methods no Python code calls?

## 4. B - FreeCAD and OpenSCAD

**Sides.** FreeCAD's OpenSCAD workbench (`src/Mod/OpenSCAD`, Python), and OpenSCAD's C++
(project `openscad`). These are two programs and two projects in the graph.

**Mechanisms 5 and 3.**
1. *The process boundary.* `OpenSCADUtils.callopenscad()` (line 138) and
   `callopenscadstring()` run the `openscad` binary with command-line options and an output
   format (`csg` by default). The options join to OpenSCAD's option parsing in `src/openscad.cc`.
   The format joins to `FileFormat::CSG` (`src/openscad.cc:472`, `src/io/export.cc`).
2. *The CSG vocabulary.* This is the main join. Each CSG node name (`cube`, `cylinder`,
   `multmatrix`, `hull`, `minkowski`, ...) is
   - registered by OpenSCAD with `Builtins::init("cylinder", ...)` (81 in `src/core`);
   - written by its node class's `toString()` (e.g. `CylinderNode::toString`,
     `src/core/primitives.cc:409`);
   - read by FreeCAD's PLY grammar (`importCSG.py`, 50 `p_*` handlers, e.g.
     `p_cylinder_action`, line 1086);
   - written in the other direction by `exportCSG.py`.

   Endpoints: `csg-node:<name>`, with parameter names (`h`, `r1`, `r2`, `center`, `$fn`) as
   sub-keys.
3. *What each node becomes in FreeCAD.* The FreeCAD types a handler creates
   (`addObject("Part::Cylinder")`, `Part::MultiFuse`, ...). These join to the type lift's
   `DocumentObjectType` nodes, which answers the 2026-12-07 question "which actions create a
   `Part::MultiFuse`".

**Extraction.**
- OpenSCAD's side: an AST match on `Builtins::init` plus the `toString()` of the node classes.
- FreeCAD's side: the PLY grammar is in docstrings (`p_*` functions), which PLY itself turns
  into a table. Reading the grammar the way PLY does keeps us aligned with it. `addObject`
  calls in the handlers are string literals.
- The command line: `argv` literals in `callopenscad*`, matched against OpenSCAD's option
  table.

**The lift (`cg-lift-boundaries`, 2026-12-11; rules in `packages/boundaries/.../csg.py`).**
The CSG part only; the command line (item 1) is not lifted yet.
- *Endpoints:* `csg-node:<name>` and `csg-param:<name>.<param>`, shared by both projects.
- *OpenSCAD writes* (`USES {role: emits}` from the function, `DECLARES` from the node class):
  a class's `toString()` that starts with `"cylinder("` names the node; otherwise its `name()`
  does (the extractor's `ret` records: `return "union";`). The parameters are the `"..., h = "`
  literals in `toString()`. The `Builtins::init` registrations are not used: they name the
  language's modules (`translate`), not the nodes it writes (`multmatrix`).
- *FreeCAD reads* (`USES {role: parses}` from the `p_*` handler): a reserved token of
  `tokrules.py` followed by `LPAREN` in the handler's docstring production, as PLY reads it.
  `params` are the keys it reads (`p[3]['h']`, `p[3].get('center')`); `creates` the types of
  its direct `addObject("Part::Cylinder")` calls, which join the type lift's
  `:DocumentObjectType` nodes (starter query 23).
- *FreeCAD writes* (`exportCSG.py`, `USES {role: emits}`): string constants that start with a
  node name and `(`, with the `name = ` parameters after them.
- The files are data in `boundaries.toml`, read with `git show` at the run's revision.

First results (dev runs: OpenSCAD `src/core`, FreeCAD `bee2c38680`), answering the competency
questions below:
- *OpenSCAD writes, FreeCAD cannot import:* `roof` and `fill` (and `root`, `list`, which do not
  appear in CSG files).
- *FreeCAD reads, OpenSCAD no longer writes:* `glide` and `subdiv`, both only in
  `p_not_supported`.
- *Parameters FreeCAD reads that OpenSCAD's `toString()` does not name:* `rotate_extrude.file`
  and `.layer` (an older form), and some the lift misses: `$fn` / `$fa` / `$fs` are written by
  `CurveDiscretizer`'s `operator<<`, `offset`'s `r` / `delta` come from a conditional
  (`auto var = isRadius ? "(r = " : "(delta = "`).
- *What each node becomes:* `cylinder` -> `Part::Cylinder`, `Part::Cone`, `Part::Prism`, ...;
  `difference` -> `Part::Cut`. Nodes whose handlers build objects through helpers (`union`,
  `hull`) have no `creates` yet: that needs Python CALLS, so it is a follow-up.

**What reasoning adds.** It describes how a parameter maps when the conversion is not one to one
(e.g. `multmatrix` to a FreeCAD placement), and it checks the versions the boundary
depends on.

**Competency questions.**
- Which CSG nodes can OpenSCAD emit that importCSG does not handle?
- Which OpenSCAD changes since the last sync touched a node FreeCAD reads?
- Which FreeCAD type does each node become?

## 5. C - LinuxCNC: Python and C/C++

**Sides.** LinuxCNC's Python (`lib/python`: QtVcp, GladeVCP, AXIS and the other screens,
`hal.py`, remap and oword plugins) and its C and C++ (`src/emc`, `src/hal`).

**Python to C/C++ (mechanism 1).** Extension modules, built as `.so` files into `lib/python/`.
Our Python extractor records `import linuxcnc` as an unresolved `PyExternal` today.

| Module | Defined in | How |
|---|---|---|
| `linuxcnc` | `src/emc/usr_intf/axis/extensions/emcmodule.cc` | CPython `PyModuleDef` (line 3354), types whose attributes are `PyMemberDef` / `PyGetSetDef` tables over the status structures (`Stat_members`, line 1136; `Stat_getsetlist`, line 1614) |
| `_hal` (wrapped by `hal.py`) | `src/hal/halmodule.cc` | CPython `PyModuleDef` |
| `gcode` | `src/emc/rs274ngc/gcodemodule.cc` | pybind11 (`PYBIND11_MODULE`; corrected 2026-12-11, was listed as CPython); runs the interpreter for previews |
| `_togl`, `tkdar` | `src/emc/usr_intf/axis/extensions/` | CPython (C) |
| `interpreter`, `emccanon` | `src/emc/rs274ngc/interpmodule.cc`, `canonmodule.cc` | Boost.Python, **embedded**: registered as built-ins (`rs274ngc_pre.cc:121`) for the interpreter's Python plugins |
| `lineardeltakins`, `rotarydeltakins` | `src/emc/kinematics/` | Boost.Python |

Endpoints: `py-module:<name>`, `py:<module>.<function>`, `py:<module>.<Type>.<member>`. A
member defined in a `PyMemberDef` table maps to a **field** of a C struct. `stat.position`
is a read of the status structure, which links Python screens to the data the task process
publishes.

**C/C++ to Python (mechanisms 1 and 3).**
- `gcodemodule.cc` forwards canonical calls to a Python object's methods by name (e.g.
  `forward9("straight_feed", ...)`, line 315). This is the preview's canon implementation, the
  second of the three programs that define `STRAIGHT_FEED`.
- The interpreter calls Python plugins (remap, oword subroutines, named parameters) through
  `python_plugin->call(...)` (`interp_python.cc`, `interp_namedparams.cc`,
  `rs274ngc_pre.cc`).

**Link-time polymorphism (mechanism 7), found while writing this.** `STRAIGHT_FEED` is defined
in `src/emc/task/emccanon.cc:1706` (task), `src/emc/rs274ngc/gcodemodule.cc:514` (preview) and
`src/emc/sai/saicanon.cc:428` (the stand-alone interpreter). The USRs are the same, so the
loader merges the three into one node: the graph will hold one of the three implementations
of the interpreter's output interface. A fix needs build targets, so that each definition
belongs to the program it is linked into (open item 3).

**Extraction.**
- `PyModuleDef`, `PyMethodDef`, `PyMemberDef` and `PyGetSetDef` are static initialiser
  tables: an AST match on their initialiser lists gives (Python name, C function or field).
- `BOOST_PYTHON_MODULE` bodies are `def("name", &fn)` and `class_<T>("Name").def(...)` call
  chains: an AST match as well.
- `forward*("name", ...)` and `python_plugin->call(...)`: string literals at the call sites.

**The lift (`cg-lift-boundaries`, 2026-12-11; rules in `rules.py` and `cppbind.py`).**
- *CPython tables:* the rules of boundary A, unchanged: `linuxcnc`, `_hal` (types
  `hal.component`, `hal.item`, ...), `_togl`, `tkdar`. `PyMemberDef` attributes are
  `IMPLEMENTS`-ed by the status-structure field (66 of `linuxcnc.stat`'s 99 attributes; the
  rest are `PyGetSetDef` functions such as `Stat_position`).
- *Boost.Python:* in `init_module_<name>()`, `def("f", &fn)`, `class_<T>("Name")` and its
  `.def` / `.add_property` (getter and setter). 163 functions (`emccanon.CHANGE_TOOL`), 9
  methods and 108 properties of `interpreter.Interp`. `enum_` values are not lifted.
- *pybind11:* `m.def("f", ...)` in `pybind11_init_<name>()`: `gcode.parse` and four more;
  lambdas have no function to implement them, so they are declared only.
- *Calls back into Python:* in `gcodemodule.cc` (listed in `boundaries.toml`), the names given
  to `forward*`, `attr` and `hasattr` are `py-callback:gcode.canon.<name>` endpoints used by the
  C++ canon function; Python methods of that name implement them (`pattern`): `straight_feed`
  -> `rs274.interpret.Translated.straight_feed` and `PrintCanon.straight_feed`. 58 uses, 28
  names implemented.
- *Python uses:* as in boundary A. Two refinements made here, applied to every boundary: names
  of Python's built-in, Qt-signal and logging methods (`get`, `connect`, `debug`) are never
  linked by name (they were `hal.item.get` 540 times and `_hal.connect` 418 times), and each
  pattern link carries `py_candidates`, the project's own Python methods of the same name.

On a scratch run of LinuxCNC master: 590 endpoints; 179 exact Python uses (`hal.component`,
`linuxcnc.stat`, `linuxcnc.ini`, `linuxcnc.command`), about 4,100 by name; QtVcp uses 43 of the
endpoints (`stat.poll`, `command.wait_complete`, `command.mdi`, ...). Starter query 24.

Not lifted yet, and why:
- *Attribute reads* (`s.position` after `s.poll()`): Python's side records calls only, so the
  first competency question has its C side (field and getter) but not its readers. Needs
  attribute-read records in `cg-extract-py`.
- *Which C++ writes a status field:* C++ writes to fields are not facts yet (only types used).
- *Remaps and oword plugins:* `python_plugin->call(module, name, ...)` takes names from
  variables and the INI file, so there is nothing static to join; a job for reasoning.
- *The three canon programs:* still one merged node per canon function (open item 3).

**What reasoning adds.** It works out which Python object a forwarded call reaches (the
callback object passed to `gcode.parse`). It also writes the contract text for the status
structures (units, which process writes them, how often).

**Competency questions.**
- Which Python screens read `stat.<field>`, and which C++ writes that field?
- What does a remap call into?
- Which `linuxcnc` methods does QtVcp use?

## 6. Open items

1. **The graph model for boundaries.** *Accepted 2026-12-11 (§2); active in the schema for what
   the lift writes, `planned` for `BuildTarget`, `BUILT_FROM`, `LINKS`, `MATCHES`; open
   questions in §2.5.* Turn the working shape of §2 into proper edge and
   property definitions in the LinkML fact schema, to be imported into Neo4j as key
   relationships for Cypher and for reasoning queries. First check what the standards
   already define (*verify* each):
   - SCIP's and LSIF's *monikers*: symbol identity across packages and languages.
   - Kythe's edge kinds, including the edges between generated code and its source.
   - Web Annotation for the evidence anchors.
   - PROV-O for how each link was derived.
   - SPDX 3.0's relationships, for the coarse boundaries between programs.

   Adopt a standard where one fits, specialise it where it nearly fits, and define our own
   only for what is left. This is the same rule as the `provenance` annotations in
   `code_analysis.yaml`. Also tracked in cadcam-kg's research plan (task R36).
2. **References in `cg-extract-cpp`.** *Done 2026-12-11 (schema 0.5):* `refs` edges (loaded as
   `REFERENCES`), `callarg` and `init` records (extraction-tools.md §3). On LinuxCNC they give
   188 initialiser tables (13 `PyMethodDef`, 5 `PyMemberDef`, 3 `PyGetSetDef`, 3 `PyModuleDef`,
   9 `PyTypeObject`, ...), 18,874 calls with key arguments and 1,653 references.
3. **Build targets.** Which program or library each translation unit is linked into: the CMake
   File API for FreeCAD and OpenSCAD, the autotools targets for LinuxCNC. Needed for mechanism
   7, and for the module boundaries in general.
4. **Later boundaries:**
   - the HAL pin namespace;
   - NML messages;
   - Coin3D and OpenCASCADE surfaces (index their headers, or index them as projects);
   - Qt and boost signals;
   - preference paths;
   - the canonical interface across LinuxCNC's programs.
