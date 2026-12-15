# CAD/CAM programme - what its projects set for each tool

<!-- Generated from streams/cadcam.yaml by `uv run cg-scan-sources render`. Do not edit. -->

**Stream:** `cadcam`  
**Checked against:** codegraph@1d200aa, 2026-12-15  
**Projects:** `freecad`, `openscad`, `linuxcnc`, `nodegraphqt`, `graphkit-core`

The programme around cadcam-kg: FreeCAD, OpenSCAD, LinuxCNC and NodeGraphQt as upstream projects, and graphkit-core as the programme's own code, all loaded into one graph and told apart by their project.

Values come from the projects' profiles (`packages/schema/src/codegraph_schema/projects/`); what each key does, and what codegraph does the same for every stream, is on the tool pages. A project with no value for any key of a tool does not use that tool.

## git

Tool page: [git.config.md](../git.config.md)

| Key | freecad | openscad | linuxcnc | nodegraphqt | graphkit-core |
|---|---|---|---|---|---|
| `root` | `~/src/FreeCAD` | `~/src/openscad` | `~/src/linuxcnc` | `~/src/NodeGraphQt` | `~/src/graphkit-core` |
| `git.paths` | `src` | `src` | `src`, `lib/python`, `share/qtvcp`, `docs/src` | `NodeGraphQt` | `src` |
| `git.suffixes` | `.cpp`, `.cxx`, `.h`, `.hpp`, `.py`, `.pyi`, `.ui`, `.xml` | `.cc`, `.cpp`, `.c`, `.h`, `.hpp`, `.y`, `.l`, `.ui` | `.c`, `.cc`, `.cpp`, `.h`, `.hh`, `.hpp`, `.comp`, `.py`, `.ui`, `.adoc` | `.py` | `.py` |
| `sync.policy` | `follow` | `follow` | `follow` | `pin` | `follow` |
| `sync.branch` | `main` | `master` | `master` |  | `main` |
| `sync.ref` |  |  |  | `v0.6.44` |  |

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

| Key | freecad | openscad | linuxcnc | nodegraphqt | graphkit-core |
|---|---|---|---|---|---|
| `python.paths` | `src/*.py` | (none) | `lib/python/*.py`, `src/*.py`, `share/qtvcp/*.py` | `NodeGraphQt/*.py` | `src/graphkit_core/*.py` |
| `python.exclude` | `src/3rdParty/` |  | (none) |  |  |
| `python.strip_prefix` | `src/` |  | `lib/python/` | (empty) | `src/` |
| `flow.load` | `True` |  |  | `True` | `True` |

Notes from the profiles:

- freecad `python.paths`: git pathspecs
- openscad `python.paths`: no Python in OpenSCAD's own code worth indexing
- linuxcnc `python.paths`: git pathspecs
- freecad `python.strip_prefix`: src/Mod/Part/Init.py -> Mod.Part.Init
- linuxcnc `python.strip_prefix`: lib/python/qtvcp/core.py -> qtvcp.core (its import name)
- nodegraphqt `python.strip_prefix`: NodeGraphQt/base/node.py -> NodeGraphQt.base.node
- graphkit-core `python.strip_prefix`: src/graphkit_core/perspective/resolve.py -> graphkit_core.perspective.resolve
- freecad `flow.load`: Python control flow: 161k blocks
- nodegraphqt `flow.load`: control flow (schema 0.6): small (5.7k blocks); decided 2026-12-11
- graphkit-core `flow.load`: load control-flow blocks (flow.jsonl) with the facts
