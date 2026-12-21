# CAD/CAM programme - what its projects set for each tool

<!-- Generated from streams/cadcam.yaml by `uv run cg-scan-sources render`. Do not edit. -->

**Stream:** `cadcam`  
**Checked against:** codegraph@1d200aa, 2026-12-15  
**Projects:** `freecad`, `openscad`, `linuxcnc`, `nodegraphqt`, `graphkit-core`, `qt-graphkit`, `qt-graphkit-app`

The programme around cadcam-kg: FreeCAD, OpenSCAD, LinuxCNC and NodeGraphQt as upstream projects, and graphkit-core, qt-graphkit and qt-graphkit-app as the programme's own code, all loaded into one graph and told apart by their project.

Values come from the projects' profiles (`packages/schema/src/codegraph_schema/projects/`); what each key does, and what codegraph does the same for every stream, is on the tool pages. A project with no value for any key of a tool does not use that tool.

## Builds

What writes each C and C++ project's compile database, and the configure options that decide which code is compiled, hence parsed. How codegraph reads a database: [compile-database.config.md](../compile-database.config.md).

### freecad

**Written by:** CMake (Ninja generator), CMAKE_EXPORT_COMPILE_COMMANDS from FreeCAD's own presets  
**Recipe:** Configured once with FreeCAD's pixi task configure-release (cmake --preset conda-linux-release, the upstream preset, unchanged); built by the profile's build.command (pixi run build-release). docs/projects.md, FreeCAD.

**Database:** 2026-12-15 - 3703 entries in the command form, none duplicated, none for a missing file; the 2026-12-14 run parsed 2177 of them (the rest are 3rdParty, moc and qrc units, skipped by the profile).

| Option | Status | Ours | Meaning |
|---|---|---|---|
| `cmake --preset conda-linux-release` | chosen | unchanged | FreeCAD's own configure preset for a conda (pixi) build on Linux in release mode; every option below comes from it or from FreeCAD's CMake defaults. |
| `CMAKE_CXX_COMPILER` | chosen | pixi's clang++ 21.1.8 (conda-forge) | The compiler the database names; its version must match libclang's. |
| `CMAKE_BUILD_TYPE` | chosen | Release | Release defines NDEBUG and optimisation flags. |
| `BUILD_DESIGNER_PLUGIN, BUILD_JTREADER, BUILD_TEMPLATE, BUILD_TRACY_FRAME_PROFILER` | unreviewed | OFF (default) | Modules FreeCAD builds only when asked. |
| `ENABLE_DEVELOPER_TESTS, BUILD_TEST` | chosen | ON (from the preset) | Build FreeCAD's C++ unit tests (tests/). |
| `FREECAD_USE_EXTERNAL_SMESH` | unreviewed | ON (from the preset) | Use the system's (conda's) SMESH instead of the copy in src/3rdParty. |
| `FREECAD_USE_PCH` | unreviewed | OFF (from the preset) | Precompiled headers. |

- `CMAKE_CXX_COMPILER` - why: A mismatched libclang broke FreeCAD's first parse (docs/projects.md, Why the compiler version matters).
- `CMAKE_BUILD_TYPE` - note: Code under #ifndef NDEBUG (debug checks, some asserts) is not parsed; a Debug configuration would show it.
- `BUILD_DESIGNER_PLUGIN, BUILD_JTREADER, BUILD_TEMPLATE, BUILD_TRACY_FRAME_PROFILER` - note: Their sources are not in the database, so not in the graph; every other BUILD_* module is ON.
- `ENABLE_DEVELOPER_TESTS, BUILD_TEST` - note: The tests are parsed (profile cpp.project_dirs includes tests), so questions about which tests cover a function can be answered.
- `FREECAD_USE_EXTERNAL_SMESH` - note: SMESH is not compiled, so calls into it are external symbols either way (3rdParty is skipped).
- `FREECAD_USE_PCH` - note: With precompiled headers each entry would also load a .pch built by the compiler; not tried with libclang.

### openscad

**Written by:** CMake (Ninja generator), CMAKE_EXPORT_COMPILE_COMMANDS passed at configure  
**Recipe:** Configured once with the cmake command in docs/projects.md (OpenSCAD); built by the profile's build.command (ninja -C build/release).

**Database:** 2026-12-15 - 301 entries in the command form (written 2026-12-09), 4 for a file that also has another entry, none for a missing file; the 2026-12-15 run parsed 265 (submodules and uic/moc units skipped by the profile).

| Option | Status | Ours | Meaning |
|---|---|---|---|
| `CMAKE_C_COMPILER, CMAKE_CXX_COMPILER` | chosen | /usr/bin/clang-21, /usr/bin/clang++-21 | The compilers the database names; their version must match libclang's. |
| `CMAKE_EXPORT_COMPILE_COMMANDS` | chosen | ON | Write the database for every target, not only the three OpenSCAD marks itself. |
| `CMAKE_BUILD_TYPE` | chosen | Release | Release defines NDEBUG and optimisation flags. |
| `EXPERIMENTAL` | chosen | ON | Compile OpenSCAD's experimental features. |
| `ENABLE_TESTS` | chosen | OFF | Build OpenSCAD's tests. |
| `ENABLE_PYTHON` | unreviewed | OFF (default) | Compile OpenSCAD's Python scripting support. |
| `ENABLE_HIDAPI, ENABLE_SPNAV, ENABLE_GAMEPAD, ENABLE_CAIRO` | declined | AUTO (default) | Optional input devices and export; AUTO builds them when the library is found. |

- `CMAKE_C_COMPILER, CMAKE_CXX_COMPILER` - why: Must match libclang 21 (docs/projects.md, Why the compiler version matters).
- `EXPERIMENTAL` - note: Their code is in the graph; OpenSCAD's own releases are built without it.
- `ENABLE_TESTS` - note: Its C++ test code is not parsed.
- `ENABLE_PYTHON` - note: Its sources are not in the database, so not in the graph.
- `ENABLE_HIDAPI, ENABLE_SPNAV, ENABLE_GAMEPAD, ENABLE_CAIRO` - why: "May be disabled at configure time; that does not matter for analytics" (docs/projects.md).

### linuxcnc

**Written by:** bear --append around make (autotools cannot write a database)  
**Recipe:** Configured once in src/ with ./configure in docs/projects.md (LinuxCNC); built by the profile's build.command, which also drops entries for files that no longer exist.

**Database:** 2026-12-15 - 533 entries in the arguments form, 2 internal -cc1 calls (dropped), 40 for a HAL source compiled twice (user space and real time), none for a missing file; the 2026-12-15 run parsed 493.

| Option | Status | Ours | Meaning |
|---|---|---|---|
| `CC, CXX` | chosen | clang-21, clang++-21 | The compilers configure records; their version must match libclang's. |
| `--with-realtime=uspace` | chosen | uspace | Build the user-space real-time system instead of kernel modules. |
| `--disable-check-runtime-deps` | chosen | disabled | Do not check for programs LinuxCNC needs only when it runs. |
| `debian/configure no-docs` | chosen | no-docs | Leave the documentation build out of the build dependencies. |
| `bear --append` | chosen | --append | Add to the existing database rather than replace it. |

- `CC, CXX` - why: Must match libclang 21 (linuxcnc.toml, first lines).
- `--with-realtime=uspace` - why: uspace keeps real-time kernel modules out (docs/projects.md).; note: Kernel-module variants of the real-time code are not parsed.
- `--disable-check-runtime-deps` - note: Changes nothing that is compiled.
- `bear --append` - why: The build is incremental: without --append, entries for files make did not rebuild would be lost (linuxcnc.toml, [build]).

## compile-database

Tool page: [compile-database.config.md](../compile-database.config.md)

| Key | freecad | openscad | linuxcnc | nodegraphqt | graphkit-core | qt-graphkit | qt-graphkit-app |
|---|---|---|---|---|---|---|---|
| `build.command` | `pixi run build-release` | `nice -n 10 ninja -C build/release -j 12` | `mkdir -p build/analytics && cd src && nice -n 10 bear --append --output ../build/analytics/compile_commands.json -- make -j12 && python3 -c 'import json,os,sys; p="../build/analytics/compile_commands.json"; d=json.load(open(p)); k=[e for e in d if os.path.exists(os.path.join(e["directory"], e["file"]))]; json.dump(k, open(p, "w"), indent=1); print(len(k), "of", len(d), "compile commands kept")'` | (empty) | (empty) | (empty) | (empty) |
| `cpp.build` | `build/release` | `build/release` | `build/analytics` |  |  |  |  |

Notes from the profiles:

- freecad `build.command`: run in the checkout; writes compile_commands.json
- openscad `build.command`: incremental; configure: docs/projects.md
- nodegraphqt `build.command`: pure Python: nothing to build
- graphkit-core `build.command`: pure Python: nothing to build
- qt-graphkit `build.command`: pure Python: nothing to build
- qt-graphkit-app `build.command`: pure Python: nothing to build
- freecad `cpp.build`: compile_commands.json here
- linuxcnc `cpp.build`: only compile_commands.json (bear output); objects stay in src/

## git

Tool page: [git.config.md](../git.config.md)

| Key | freecad | openscad | linuxcnc | nodegraphqt | graphkit-core | qt-graphkit | qt-graphkit-app |
|---|---|---|---|---|---|---|---|
| `root` | `~/src/FreeCAD` | `~/src/openscad` | `~/src/linuxcnc` | `~/src/NodeGraphQt` | `~/src/graphkit-core` | `~/src/qt-graphkit` | `~/src/qt-graphkit-app` |
| `git.paths` | `src` | `src` | `src`, `lib/python`, `share/qtvcp`, `docs/src` | `NodeGraphQt` | `src` | `src` | `src` |
| `git.suffixes` | `.cpp`, `.cxx`, `.h`, `.hpp`, `.py`, `.pyi`, `.ui`, `.xml` | `.cc`, `.cpp`, `.c`, `.h`, `.hpp`, `.y`, `.l`, `.ui` | `.c`, `.cc`, `.cpp`, `.h`, `.hh`, `.hpp`, `.comp`, `.py`, `.ui`, `.adoc` | `.py` | `.py` | `.py` | `.py` |
| `sync.policy` | `follow` | `follow` | `follow` | `pin` | `follow` | `follow` | `follow` |
| `sync.branch` | `main` | `master` | `master` |  | `main` | `main` | `main` |
| `sync.ref` |  |  |  | `v0.6.44` |  |  |  |

Notes from the profiles:

- freecad `sync.policy`: fast-forward the branch when the checkout is clean
- nodegraphqt `sync.policy`: check out this tag; move it when qt-graphkit moves

## libclang

Tool page: [libclang.config.md](../libclang.config.md)

| Key | freecad | openscad | linuxcnc |
|---|---|---|---|
| `cpp.compiler` | `.pixi/envs/default/bin/clang++` | `/usr/bin/clang++-21` | `/usr/bin/clang++-21` |
| `cpp.build` | `build/release` | `build/release` | `build/analytics` |
| `cpp.project_dirs` | `src`, `tests` | `src` | `src`, `include` |
| `cpp.exclude` | `/3rdParty/` | `/submodules/` | (none) |
| `cpp.skip_tu` | `/3rdParty/` | `/submodules/` | (none) |
| `cpp.skip_tu_names` | `qrc_`, `moc_`, `mocs_compilation.cpp` | `qrc_`, `moc_`, `mocs_compilation.cpp` | `qrc_`, `moc_` |
| `cpp.generated` |  |  | `src/objects/` |
| `flow.cpp_paths` | `src/` |  |  |

Notes from the profiles:

- freecad `cpp.compiler`: relative to root; must match libclang 21
- freecad `cpp.build`: compile_commands.json here
- linuxcnc `cpp.build`: only compile_commands.json (bear output); objects stay in src/
- freecad `cpp.project_dirs`: plus the build dir (generated files)
- linuxcnc `cpp.project_dirs`: src/objects holds the C that halcompile makes from .comp files
- freecad `cpp.exclude`: vendored code inside them
- freecad `cpp.skip_tu`: whole translation units not parsed
- openscad `cpp.skip_tu`: manifold, Clipper2, ...: calls into them become externals
- linuxcnc `cpp.generated`: File.generated: halcompile output (C from src/hal/components/*.comp)
- freecad `flow.cpp_paths`: C++ control flow of every function under src/ (2026-12-11)

## python-ast

Tool page: [python-ast.config.md](../python-ast.config.md)

| Key | freecad | openscad | linuxcnc | nodegraphqt | graphkit-core | qt-graphkit | qt-graphkit-app |
|---|---|---|---|---|---|---|---|
| `python.paths` | `src/*.py` | (none) | `lib/python/*.py`, `src/*.py`, `share/qtvcp/*.py` | `NodeGraphQt/*.py` | `src/graphkit_core/*.py` | `src/qt_graphkit/*.py` | `src/qt_graphkit_app/*.py` |
| `python.exclude` | `src/3rdParty/` |  | (none) |  |  |  |  |
| `python.strip_prefix` | `src/` |  | `lib/python/` | (empty) | `src/` | `src/` | `src/` |
| `flow.load` | `True` |  |  | `True` | `True` | `True` | `True` |

Notes from the profiles:

- freecad `python.paths`: git pathspecs
- openscad `python.paths`: no Python in OpenSCAD's own code worth indexing
- linuxcnc `python.paths`: git pathspecs
- freecad `python.strip_prefix`: src/Mod/Part/Init.py -> Mod.Part.Init
- linuxcnc `python.strip_prefix`: lib/python/qtvcp/core.py -> qtvcp.core (its import name)
- nodegraphqt `python.strip_prefix`: NodeGraphQt/base/node.py -> NodeGraphQt.base.node
- graphkit-core `python.strip_prefix`: src/graphkit_core/perspective/resolve.py -> graphkit_core.perspective.resolve
- qt-graphkit `python.strip_prefix`: src/qt_graphkit/<package>/x.py -> qt_graphkit.<package>.x
- qt-graphkit-app `python.strip_prefix`: src/qt_graphkit_app/<package>/x.py -> qt_graphkit_app.<package>.x
- freecad `flow.load`: Python control flow: 161k blocks
- nodegraphqt `flow.load`: control flow (schema 0.6): small (5.7k blocks); decided 2026-12-11
- graphkit-core `flow.load`: load control-flow blocks (flow.jsonl) with the facts
- qt-graphkit `flow.load`: load control-flow blocks (flow.jsonl) with the facts
- qt-graphkit-app `flow.load`: load control-flow blocks (flow.jsonl) with the facts
