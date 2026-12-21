# Tool tasks: getting to know the codegraph tools

Written 2026-11-28. A working checklist for learning the installed graph tools, and for using
what you learn to refine the schema toward directed, AI-assisted code development: Claude
plans and checks FreeCAD changes from the graph while you decide each step. Background:
[explore-and-refactor.md](explore-and-refactor.md) (plan and to-do),
[build-log-2026-11.md](build-log-2026-11.md) (first runs), [decisions.md](decisions.md) (why things are the way they are).

## 1. What is installed

What each extractor records, its blind spots and the formats it follows: [extraction-tools.md](extraction-tools.md).

### Building the graph (NUC, `~/projects/codegraph`, run with `uv run`)

| Tool | Purpose |
|---|---|
| `cg-extract-cpp` | Parses FreeCAD's C++ with libclang 21 from `build/release/compile_commands.json`: symbols keyed by USR, calls with call-site positions, overrides, inheritance, type use, includes, lines and complexity. Parallel and resumable; `--match` re-parses a subset. |
| `scripts/overnight-parse.sh` | Runs the full C++ extraction (~1.1 h, 2,167 TUs) as the `codegraph-parse` user service, which blocks sleep and survives closing VS Code. |
| `cg-extract-py` | FreeCAD's Python: modules, classes, functions, imports (`python.jsonl`). |
| `cg-extract-git` | Git history: churn and authors per file, files that change together (`git.jsonl`). |
| `cg-load` | Loads a run from `~/.cache/codegraph/runs/<run>/` into Neo4j. It replaces that project's facts only; annotations and anything without a codegraph project are never touched. Use `--dry-run` for counts only. Add `--lift-types --scan-types` (the normal case) to rebuild the FreeCAD types in the same command. |

### Storing and querying it

| Tool | Purpose |
|---|---|
| Neo4j 5.26.34 Community + APOC (Docker, on the database server) | The graph database. Loaded: run `2026-11-27-freecad-226841e6cd`, schema 0.2: 135,200 symbols, 434,072 CALLS (718,468 call sites), 24,816 OVERRIDES. |
| Neo4j Browser (port 7474) | Ad-hoc Cypher and visual expansion of nodes; the place to learn the schema by hand. |
| Starter queries, `queries/starter/01–20` | 20 read-only questions with one editable input each: schema, find symbol, callers/callees, hierarchy, members, coupling, hotspots, untested code, tests for a function, impact, include fan-in, co-change, Python importers, overriders, call sites, virtual callers, override chains. |
| `cg-check-queries` | Runs every query in `queries/` and fails if one errors or returns nothing. Keeps the pack honest after a reload or FreeCAD update. |
| `cg-check-answers` | Asks the questions in `questions/`, whose answers were found without the graph, and scores recall and precision. Fails when an answer gets worse. |
| `cg-lift-types` | Lifts FreeCAD's type system from the loaded facts: `DocumentObjectType`, `ExtensionType`, `ViewProviderType`, `PropertyType` with `DERIVES_FROM`, `HAS_EXTENSION`, `DECLARES_PROPERTY` and `IMPLEMENTED_BY` (to `:Class`). `cg-load` wipes these, so run it after every load, or use `cg-load --lift-types`. One transaction; `--dry-run` for counts only. Schema: `packages/freecad-types/linkml/freecad_types.yaml`; narrative: `docs/freecad-type-system.md`. |
| `scripts/nightly.sh` | The night run (user timer `codegraph-nightly@<stream>`, 23:30): fast-forward FreeCAD if clean on main, build, extract (skipped if the revision is already loaded; `FORCE_REINDEX=1`), `cg-load --lift-types --scan-types`, `cg-annotations load` after the last load, your post-run hooks (`~/.config/codegraph/nightly.d`), the day's queued tasks, then the baselines. `install`, `start`, `queue "<cmd>"`, `status`, `run --dry-run`. Morning summary: `~/.cache/codegraph/nightly-latest/summary.txt`. Needs `sudo loginctl enable-linger $USER` to run while logged out. |
| `cg-propose` | Drafts refactor proposals for one module as `annotations/proposals/*.yaml` (kind `missing-override`: methods overriding a base method whose in-class declaration lacks `override`/`final`; macro-declared and out-of-class definitions are skipped; per class, all overriding members or none: a plain `TYPESYSTEM_HEADER()`-style macro gets a companion proposal switching it to its `_WITH_OVERRIDE` variant, other unmarked macros drop the class, Qt's `Q_OBJECT` is exempt). Never edits source; reads it at the run's revision. `--dry-run` for counts. |
| `cg-annotations` | `load` overlays the annotation files on the graph (also `cg-load --annotations`); `report` lists proposals for review. Review = edit `status` / `reviewer` / `review_note` in the YAML and commit. |
| `cg-scan-types` | After the lift: reads FreeCAD source text at the line ranges the facts give and adds what clang does not record - `HAS_VIEW_PROVIDER` (from `getViewProviderName()`, inherited where not overridden), property `group`/`doc` (`ADD_PROPERTY_TYPE`; a constructor registering an inherited field gets its own declaration with `field_in`), `*Python` base types and `abstract`, Python feature types with their properties and `BASED_ON`, and `Workbench` nodes from `InitGui.py`. Refuses unless `$FREECAD_SRC` (default `~/src/FreeCAD`) is clean and at the loaded run's revision. `--dry-run` for counts. |
| MCP server `codegraph-neo4j` (official neo4j/mcp 2.1.2, read-only) | Lets Claude query the graph during a session: `get-schema` and `read-cypher`, with no write tool. Started from `.mcp.json` via `scripts/neo4j-mcp.sh` (`--check` tests the connection). |

### Editing and dashboards (installed 2026-11-29)

| Tool | Purpose |
|---|---|
| NeoDash Labs 2.4.11 (container next to Neo4j, port 5005) | Saved dashboards (hotspots, coupling, test reach). Connect it to your Neo4j's Bolt address as `neo4j`. Dashboards saved in Neo4j survive `cg-load`; export each one as JSON into `dashboards/` to keep it. |
| `ast-grep` 0.51.3 (`uv tool`, `~/.local/bin`) | Structural search and rewrite for C++ and Python: `ast-grep run -p '<pattern>' -l cpp`. Its `sg` alias was removed because it shadowed `/usr/bin/sg`. |
| LibCST 1.9.0 (workspace dev dependency) | Python codemods: `uv run python -m libcst.tool codemod ...`, codemods written in this repo. |
| Serena 2.1.0 (`uv tool`, `serena`) | MCP server for symbol-level C++ edits through clangd (find symbol, references, rename, replace body). Registered 2026-11-29 for **sessions started in `~/src/FreeCAD` only** (Claude Code local scope, together with `codegraph-neo4j` so a FreeCAD session can plan from the graph and edit with Serena; not in `.mcp.json` here, which stays read-only). Setup, outside this repo: `~/.serena/serena_config.yml` trusts your FreeCAD checkout and sets `web_dashboard_open_on_launch: false` (dashboard on http://127.0.0.1:24282); `~/src/FreeCAD/.serena/project.yml` (gitignored by FreeCAD) has `language_servers: [cpp]` and `ls_specific_settings.cpp.ls_path: …/codegraph/scripts/fc-clangd.sh`; `~/src/FreeCAD/compile_commands.json` symlinks to `build/release/`. clangd's background index is in `build/release/.cache/clangd`. Build or refresh it for the whole tree with `scripts/clangd-index.sh` (user service `codegraph-clangd-index`, log `~/.cache/codegraph/clangd-index.log`, about 1 h for 3,661 files at `-j=8`; unchanged files are skipped). Without it, cross-file references are incomplete. A clean build directory deletes it.Measured 2026-11-29 after the full index (35 min): clangd answers `textDocument/references` for `App::Document::recompute` with 180 references in 78 files in about 5 s. Two catches in Serena: (1) clangd loads the index only when the first file is opened, so the **first** references query in a session can come back empty; repeat it after about 20 s. (2) `find_referencing_symbols` opens every referencing file to name the enclosing symbol (5–10 s each), so a widely used symbol takes minutes. For wide fan-in, use the graph (starter queries 03 callers, 18 call sites) and keep Serena for narrow symbols and the edits themselves. |
| clangd, clang-tidy, clang-include-cleaner 21.1.8 (Ubuntu `*-21`, same version as libclang) | Rename and navigation (clangd), fix-its and checks (clang-tidy), unused and missing includes (include-cleaner). Run them through `scripts/fc-clangd.sh` and `scripts/fc-clang-tool.sh tidy|include-cleaner`, which add the pixi compiler's include setup; without it Boost headers are not found. Checked 2026-11-29 on `App/Document.cpp`, `Gui/Application.cpp`, `Part/App/TopoShape.cpp`, `planegcs/GCS.cpp`, `Sketcher/App/SketchObject.cpp`: 0 compile errors (clang-tidy 9–17 s per TU). include-cleaner's suggestions are IWYU-style (46 adds for SketchObject.cpp): review them, do not apply them in bulk. |

### Not installed

Sourcetrail fork (interactive C++ navigation): binaries for 2026.10 are for sponsors only,
and building it needs LLVM 22, Qt6 and Boost dev packages. qt-graphkit is the long-term UI.

## 2. Access from another network

If the database server's firewall admits only your usual address, use an SSH tunnel instead of
changing the firewall, and point codegraph at it (`NEO4J_URI=bolt://localhost:17687`):

```
ssh -f -N -L 17474:localhost:7474 -L 17687:localhost:7687 -L 15005:localhost:5005 <db-server>
```

Then use these in place of the usual addresses:
- Browser: http://localhost:17474, connect URL `bolt://localhost:17687`
- NeoDash: http://localhost:15005, connect URL `bolt://localhost:17687`
- Query check: `uv run cg-check-queries --uri bolt://localhost:17687`
- Claude with MCP: start it in `~/projects/codegraph` (or `~/src/FreeCAD`) as `NEO4J_MCP_URI=bolt://localhost:17687 claude`

Close the tunnel with `pkill -f 17474:localhost:7474`. At home, none of this is needed.

## 3. Checklist

Keep one running file of findings, `docs/graph-gaps.md` (format in §4). Most of the value
comes from writing down where the graph failed to answer a question. Those notes, not the
to-do list, should decide what the schema does next.

### A. Connect and orient
- [ ] A1. Open the Browser (tunnel or home address) and log in as `neo4j`. The password is
      in the server's `/opt/codegraph/.env`; read it on the server, don't copy it around.
- [ ] A2. Import `queries/starter/*.cypher` as Browser favourites (drag onto the star icon).
- [ ] A3. Run 01 (schema drawing). Match every label and relationship to the model in
      explore-and-refactor.md §1. Note anything whose meaning isn't obvious from its name.
- [ ] A4. Run `cg-check-queries`. Expect 20/20 passing.

### B. Learn the queries on one area you know
Pick a single area and stay with it for this whole section, e.g. `App::Document::recompute`
or the Sketcher solver. Change each query's first-line input to a symbol in that area.
- [ ] B1. Find and navigate: 02 find symbol, 03 callers, 04 callees, 05 call neighbourhood.
      Check a few results against the source in the editor. Are the callers really callers?
- [ ] B2. Classes: 06 ancestors, 07 descendants, 08 members, 17 overriders, 20 override chain.
- [ ] B3. Change planning: 18 call sites, 19 virtual callers, 13 impact. Compare 18 with a
      `grep` for the name: which call sites does each find that the other misses (macros,
      templates, calls from Python)?
- [ ] B4. Tests: 12 tests for a function, 11 untested complex code. Note that only direct
      C++ calls from `tests/` count, and Python tests not at all.
- [ ] B5. Whole-codebase views: 09 workbench coupling, 10 hotspots, 14 include fan-in,
      15 co-change, 16 Python importers. Note which views you would act on.
- [ ] B6. Write one query of your own for a question the pack doesn't answer; add it to
      `queries/` and rerun `cg-check-queries`.

### C. Put Claude on the graph (MCP)
- [ ] C1. Start Claude Code in `~/projects/codegraph` and approve the `codegraph-neo4j` server (the
      open item in explore-and-refactor.md §5).
- [ ] C2. Ask Claude the questions from section B in plain English, without naming queries.
      Compare its Cypher and answers with yours. Log where it guessed a wrong label,
      property or direction: those usually point at names to fix or document.
- [ ] C3. Ask questions that need several hops: "what breaks if `X` takes an extra
      parameter?", "which tests should run after changing `Y`?". Log the round trips and
      what it had to fall back to grep for.
- [x] C4. Write the schema notes Claude kept missing into the graph's documentation, or
      into a short guide it is told to read, and repeat C2. Check that its mistakes dropped.
      Done 2026-12-01: `docs/schema-guide.md` (checked against the schemas by a test) and the
      project skill `query-codegraph`. Compared on four questions (fresh agents, same answers
      checked against hand-written queries): both got 4/4 right; with the guide 14 queries and
      1 dead end, without it 21 queries and 3 dead ends (unknown property, missed `test` on
      functions, `qname` on an External). The with-guide run found two guide errors (External
      `name` is qualified; `locs` only when there are several locations), fixed.

### D. Rehearse a directed change, without editing
- [ ] D1. Choose a small real change in your area (rename, signature change, include cleanup).
- [ ] D2. Have Claude produce the plan from the graph: edit list (call sites, overrides,
      includes), tests to run, modules affected.
- [ ] D3. Check the plan by hand: grep, read the code, build the affected target. Log every
      missed or wrong item and which missing fact caused it.
- [ ] D4. Repeat D1–D3 for a different kind of change, so the gaps aren't specific to one.

### E. Refine the schema from the gap log
Rank the open schema items in explore-and-refactor.md §5 by how often each would have
prevented a logged gap, then work through them in that order. Expected candidates:
- Python-to-C++ binding links (`*Py.xml` → `*PyImp.cpp` → C++ method). Expect this to matter
  if B3/D3 found Python callers missing.
- Macro usage edges (`PROPERTY_HEADER`, `TYPESYSTEM_*`), if B3 found macro-hidden sites.
- Transitive test reach, plus linking FreeCAD's Python tests, if B4/D2 test lists were thin.
- Runs side by side plus a graph diff, and an incremental re-parse of affected TUs. These are
  needed before step F can check an edit.
- Annotations package (decision §2), to record intents and review outcomes.
- Naming aligned with Kythe or SCIP, if C2 showed names confusing Claude.

For each item: change the extractor or loader, reload, add or extend a query that proves it,
keep `cg-check-queries` passing, record the result in the commit message, and commit.

### F. First supervised edit
- [ ] F1. Pick the edit tool for the change type (explore-and-refactor.md §3: Serena,
      clang-tidy, ast-grep, LibCST) and install it.
- [ ] F2. Run the loop in explore-and-refactor.md §4 once, end to end, on a low-risk change
      (e.g. an include cleanup in one module): plan from the graph, record intent, apply with
      the tool, build and test, re-parse the affected TUs, compare the graph delta with the
      intent, then review and commit.
- [ ] F3. Log what slowed the loop down; feed it back into section E.

## 4. Gap log format (`docs/graph-gaps.md`)

```
## <date> <short question>
- Asked: <the question, in your words or as given to Claude>
- Graph answer: <right / partial / wrong / none>
- Missing or misleading fact: <what the graph lacked, or the name that misled>
- Would be fixed by: <schema item from section E, or "new: ...">
```
