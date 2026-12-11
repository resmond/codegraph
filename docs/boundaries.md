# Boundaries: where one region of a code base hands over to another

Started 2026-12-11. This catalogue records how code crosses from one region to another: between
languages, between programs, between our projects, and between a project and libraries we do
not parse. Most questions that the graph answers badly cross such a boundary: the importCSG
entries of 2026-12-07 in [graph-gaps.md](graph-gaps.md), the Python half of the dependency-graph
pilot (`experiments/llm-pilot-dag/`), and Coin3D, which shows up only as nameless `External`
stubs.

**Status: text only.** No boundary below is in the graph yet. The graph model (the edge and
property definitions) is open item 1 in §6. Until it is decided, this page uses a working
vocabulary (*endpoint*, *namespace*, `DEFINES` / `USES`), not schema names. What each extractor
reads today: [extraction-tools.md](extraction-tools.md).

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

## 2. The working shape: endpoints in namespaces

- An **endpoint** is keyed by (namespace, key), e.g. `py:Part.Shape.fuse`,
  `csg-node:multmatrix`, `py-module:linuxcnc`. The FreeCAD type lift already works this way:
  a `DocumentObjectType` is keyed by its `type_name` and stands between C++ classes, Python
  proxies and `addObject` strings.
- Each side links to the endpoint. The side that provides it `DEFINES`, `IMPLEMENTS` or
  `REGISTERS` it. The side that uses it `USES`, `CALLS`, `READS` or `WRITES` it. Every link
  carries its mechanism, its evidence (`file:line`) and its trust: *exact*, *pattern* or
  *asserted*, as for passage anchors in cadcam-kg's research plan, topic (a).
- A **pattern endpoint** stands for keys built at run time, such as
  `snprintf("%s.%d.pos-cmd", ...)`. It joins to concrete keys by a stated rule.
- Each boundary below gets a **boundary record**: its mechanism, its sides, its namespaces, the
  extractor that fills it, its trust, and a contract description. The description is a passage
  anchored to the endpoints, with a concept in the subject-matter concept scheme.

Once a boundary is in the graph, crossing it is an ordinary Cypher path: from a C++ function,
over `IMPLEMENTS` to the endpoint, to a Python function that `USES` it.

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

**What reasoning adds.** It resolves receivers that are dynamic (`getattr`, objects passed in
from elsewhere). It also writes the contract text for each binding class.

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
| `gcode` | `src/emc/rs274ngc/gcodemodule.cc` | CPython; runs the interpreter for previews |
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

**What reasoning adds.** It works out which Python object a forwarded call reaches (the
callback object passed to `gcode.parse`). It also writes the contract text for the status
structures (units, which process writes them, how often).

**Competency questions.**
- Which Python screens read `stat.<field>`, and which C++ writes that field?
- What does a remap call into?
- Which `linuxcnc` methods does QtVcp use?

## 6. Open items

1. **The graph model for boundaries.** Turn the working shape of §2 into proper edge and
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
2. **References in `cg-extract-cpp`.** Member-function pointers, string literals at registration
   calls, and initialiser tables. A, B and C all need them (extraction-tools.md, blind spot 2).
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
