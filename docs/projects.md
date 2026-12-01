# Projects: checkouts, builds and what is parsed

One graph holds several projects (schema 0.4). Each has a profile in
`packages/schema/src/codegraph_schema/projects/<name>.toml` (checkout root, C++ build, Python and
git paths, build command, sync policy); `uv run cg-project list` lists them and
`uv run cg-project <name> <field>` prints one value (what `scripts/nightly.sh` uses).
This page holds what the profiles cannot: how to get a checkout into the state the extractors
expect. The night run (`scripts/nightly.sh`) then syncs, builds, extracts and loads each project.

| Project | Profile root | Language | Build for analytics | Sync policy |
|---|---|---|---|---|
| FreeCAD | `~/src/FreeCAD` | C++ + Python | pixi `build-release` -> `build/release/compile_commands.json` | follow `main` (clean checkout only) |
| OpenSCAD | `~/src/openscad` | C++17 | CMake + Ninja with clang-21 -> `build/release/compile_commands.json` | follow `master` |
| NodeGraphQt | `~/src/NodeGraphQt` | Python | none (pure Python) | pin `v0.6.44` |

All checkouts need full history: `cg-extract-git` reads churn, authors and co-change from it.

**Checkouts elsewhere.** The profile's `root` is only a default. A machine with another layout
sets, per project, `CODEGRAPH_<NAME>_ROOT` (e.g. `CODEGRAPH_OPENSCAD_ROOT=/data/openscad`) or,
in the user config file (`~/.config/codegraph/config.toml`, also used for the Neo4j connection):

```toml
[projects.freecad]
root = "/data/checkouts/FreeCAD"
```

An explicit `--root` (or a worktree path) still wins. `uv run cg-project <name> root` shows the
resolved path; the night run and the FreeCAD helper scripts use it (`FREECAD_SRC` still works).

## Why the compiler version matters

The C++ extractor parses with libclang 21 (see CLAUDE.md, Tool versions). A project must be
configured with a matching clang so that `compile_commands.json` holds flags and include paths
libclang 21 understands; a mismatched libclang broke FreeCAD's first parse. FreeCAD's pixi
environment brings its own clang 21; OpenSCAD uses the system `clang-21`.

## FreeCAD

Build with FreeCAD's pixi environment (`pixi run build-release` in the checkout); the night run
then builds incrementally. Third-party code (`3rdParty/`), Qt resource and moc translation units
are skipped (profile `skip_tu`); calls into them become external symbols.

## OpenSCAD

Clone with submodules (Clipper2, OpenCSG, manifold, mimalloc, sanitizers-cmake) and install
OpenSCAD's build dependencies for your distribution (its README lists them). Configure once:

```bash
cd ~/src/openscad
cmake -S . -B build/release -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_C_COMPILER=clang-21 -DCMAKE_CXX_COMPILER=clang++-21 \
  -DCMAKE_EXPORT_COMPILE_COMMANDS=ON -DEXPERIMENTAL=ON -DENABLE_TESTS=OFF
nice -n 10 ninja -C build/release -j "$(nproc)"
```

The first build takes about 20 minutes on 14 cores; the night run builds incrementally
(profile `[build]`). HIDAPI and SpaceNavigator support may be disabled at configure time; that
does not matter for analytics.

What gets parsed (counts at `master` edbc49b3e, 2026-11-30): `compile_commands.json` lists
301 translation units, of which the 2026-12-01 run parsed 265 (15 minutes on 6 workers):

| Part | TUs | Treatment |
|---|---:|---|
| OpenSCAD's own `src/` (gui 67, core 65, geometry 34, glview 26, io 25, libsvg 17, ext 8, utils 6, top level 9) | 259 | parsed as project code |
| Generated: bison/flex parser and lexer in `build/release/objects`, Qt uic headers, moc | 11 | parsed (uic/moc TUs skipped by name) |
| `submodules/` (manifold 24, Clipper2 8) | 32 | skipped, like FreeCAD's `3rdParty/`; calls into them become externals |

## NodeGraphQt

Pure Python: nothing to build. The profile pins the tag `v0.6.44`, the release qt-graphkit runs,
so the graph describes the code actually in use; `master` was `v0.6.44` + 4 commits
(db8a1d1, 2026-03-12) when it was added. Move the pin when qt-graphkit moves.

## Adding a project

1. Clone it with full history under the profile's `root`.
2. Write `projects/<name>.toml` (copy the closest existing profile) and, for C++, configure a
   build with a clang 21 that writes `compile_commands.json`.
3. Add its build recipe and parse decisions to this page.
4. Add it to the night run (`NIGHTLY_PROJECTS`) or run `scripts/nightly.sh run` once by hand.
