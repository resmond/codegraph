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
| graphkit-core | `~/src/graphkit-core` | Python | none (pure Python) | follow `main` |
| LinuxCNC | `~/src/linuxcnc` | C + C++ + Python | autotools in `src/` with clang-21 under `bear` -> `build/analytics/compile_commands.json` | follow `master` |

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
so the graph describes the code actually in use. Its profile loads Python control flow
(`[flow] load = true`, schema 0.6; 5.7k blocks); `master` was `v0.6.44` + 4 commits
(db8a1d1, 2026-03-12) when it was added. Move the pin when qt-graphkit moves.

## graphkit-core

The programme's own UI-free core behind qt-graphkit (schema 0.6): small (about 100 files), so it
is the test bed for new layers before they reach the large projects. Its profile sets
`[flow] load = true`, so its loads carry Python control flow (`:BasicBlock`, `NEXT`, `INTO`),
and the starter queries for code-paths and trace-points run against it. It is not in the night
run's `PROJECTS` yet: load it by hand (`cg-extract-py --project graphkit-core`, then `cg-load`),
so the data the starter queries see only changes when someone reloads it.

## LinuxCNC

Added 2026-12-11. C (HAL, components, drivers, motion, trajectory planner), C++ (task,
interpreter, NML, tool data) and Python (QtVcp, GladeVCP, the screens' handlers). Clone with full
history (`git clone https://github.com/LinuxCNC/linuxcnc.git ~/src/linuxcnc`), then install the
build dependencies the way LinuxCNC's CI does (`.github/scripts/install-deps.sh`; needs `sudo`):

```bash
cd ~/src/linuxcnc
debian/configure no-docs
sudo apt-get install --yes --no-install-recommends devscripts equivs bear
sudo apt-get build-dep --yes --no-install-recommends .
```

Configure once, in-tree (autotools; `uspace` keeps real-time kernel modules out). Run it with a
plain `PATH`: configure records the first `python3` it finds, and a project venv on `PATH`
(e.g. another repository's `.venv`) ends up in `halcompile`'s shebang, without `yapps`:

```bash
cd ~/src/linuxcnc/src
./autogen.sh
env PATH=/usr/local/bin:/usr/bin:/bin CC=clang-21 CXX=clang++-21 \
  ./configure --with-realtime=uspace --disable-check-runtime-deps
```

The profile's `[build]` command then runs `make -j12` under `bear --append`, writing
`build/analytics/compile_commands.json` (only that file lives there; objects stay in `src/`, so
`module_of` does not file the sources under "build") and dropping entries for files that no
longer exist. The first build took under 2 minutes on 14 cores (2026-12-11). The build writes only ignored
or untracked files, so the night run's clean-checkout sync still works. `sudo make setuid` is
not needed: nothing is run.

Two extractor changes came with it: C translation units get the compiler's C include list
(`Toolchain.base_args("c")`), and relative paths in a compile entry (autotools under bear) are
resolved against its `directory` (`-working-directory`). A source compiled twice (HAL code is
built for user space, `-DULAPI`, and for real time, `-DRTAPI`) is parsed once, from the entry
with more arguments, which is the real-time one.

What gets parsed (counts at `master` 5ffa28c87b, 2026-12-11): `compile_commands.json` lists
533 entries for 493 source files (405 C, 128 C++ entries):

| Part | Files | Treatment |
|---|---:|---|
| `src/hal` (drivers 52, classicladder 40, components 25, user_comps 22, utils 15, ...) and `src/objects/hal` (140: C that `halcompile` makes from the `.comp` files) | 293 | parsed; a test run of all of them took 0.4 minutes on 4 workers with 0 errors |
| `src/emc` (tp 48, kinematics 36, rs274ngc 33, motion 17, usr_intf 12, tooldata 8, task, ...) | about 180 | parsed |
| `src/libnml`, `src/libposemath`, `src/rtapi` | the rest | parsed |

The generated component C is parsed as project code and loaded with `generated: true`
(profile `[cpp] generated`); its source of truth is the `.comp` file
beside it in `src/hal/components/` (git history is read from the `.comp`). Python: 407 files
(`lib/python`, `src`, `share/qtvcp`), all parsed; `lib/python/` is stripped from module names, so
`lib/python/qtvcp/core.py` is `qtvcp.core`, its import name.

## Control flow in a profile

`[flow] load = true` loads a project's Python control flow (`flow.jsonl`, which every run
writes); `[flow] cpp_paths` (prefixes, or patterns such as `src/Mod/*/App/`) makes `cg-extract-cpp` build C++ control flow for
functions in files under those paths, which `cg-load` then loads (`--no-flow` skips both).
Python flow is on for graphkit-core, NodeGraphQt and FreeCAD; FreeCAD also sets
`cpp_paths = ["src/"]` (2026-12-11; sizes in `extraction-tools.md` section 3).
`cg-extract-cpp --flow-path` is for a one-off elsewhere. The flow settings are part of what the
night run records as loaded, so changing them makes the next run extract and load again; a run
folder written with other flow paths is redone, not resumed.

## Adding a project

1. Clone it with full history under the profile's `root`.
2. Write `projects/<name>.toml` (copy the closest existing profile) and, for C++, configure a
   build with a clang 21 that writes `compile_commands.json`.
3. Add its build recipe and parse decisions to this page.
4. Add it to the night run (`NIGHTLY_PROJECTS`) or run `scripts/nightly.sh run` once by hand.
