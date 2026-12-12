# Running the pipeline on another machine

The pipeline (`scripts/nightly.sh`: sync, build, extract, load, then post-run steps, the day's
queue and baselines) can run on any Linux machine that has the pieces below; heavy parses do not
have to run on a development desktop. This page lists what such a machine needs and what is
planned to make partial and remote runs easier. Machine-specific deployment (keys, firewall,
power management) belongs to whoever runs the machines, not here.

## What a machine needs

| Need | Detail |
|---|---|
| Checkouts | every project in [projects.md](projects.md) at its profile `root`, with full history; this repository |
| Toolchain | git, clang-21 + libclang-21 (the extractor's libclang must match, see projects.md), cmake, ninja, pkg-config; ccache helps |
| Python | uv (this workspace); pixi for FreeCAD's build environment |
| Project build dependencies | FreeCAD: brought by its pixi environment. OpenSCAD: its distribution packages |
| Neo4j | a reachable Neo4j 5 (Bolt) and its credentials (see CLAUDE.md); APOC only for the read-only MCP server (`scripts/neo4j-mcp.sh`) |
| Disk | builds: FreeCAD about 1.3 GB, OpenSCAD about 0.2 GB (plus FreeCAD's pixi environment); runs under `~/.cache/codegraph/runs/`: FreeCAD about 1 GB each, OpenSCAD about 70 MB, NodeGraphQt under 1 MB (measured 2026-12-01) |
| Time | full extract on 6 workers (`NIGHTLY_WORKERS`): FreeCAD about 70 minutes, OpenSCAD about 15 minutes, NodeGraphQt seconds (2026-12-01) |

## One writer at a time

`cg-load` replaces one project's facts in the database. Two machines loading into the same
database at once can interleave a delete with another load. A run on one machine holds
`~/.cache/codegraph/nightly.lock` there (`flock`), which does not protect against a second machine: use a
single scheduler (one machine's timer calls the others) or a shared lock before running loads
from more than one machine.

## One entry point: `scripts/pipeline.sh`

A thin wrapper around `nightly.sh` (which runs only the steps named in `NIGHTLY_STEPS`); nothing
is duplicated. `--dry-run` walks every command without running it.

| Command | Does |
|---|---|
| `pipeline.sh status` | every project checkout (branch, head, clean, ahead/behind), revisions loaded from this machine, last runs, Neo4j connection (`cg-config`), running units, disk |
| `pipeline.sh setup` | one-time: configures each build directory that is not configured yet: FreeCAD `pixi run configure-release` (also initializes its submodules; `build-release` only builds), OpenSCAD the configure line in [projects.md](projects.md) |
| `pipeline.sh sync [project...]` | fast-forwards this repository (clean, on its branch; then `uv sync`), then the project checkouts by their sync policy |
| `pipeline.sh refresh full` | the same, then build, extract, load and post-run hooks for all projects |
| `pipeline.sh try all` or `try <project...> [--stage S]` | a real build, extract and load that leaves the main database alone: see "Try runs" |
| `pipeline.sh refresh <project...> --stage S` | from stage S on: `sync`, `build` (default), `extract` (re-parses even a revision that is already loaded), `load` (reloads the newest extracted run of the checked-out revision, no re-parse), `hooks` (post-run hooks only) |

`--bg` runs `sync` or `refresh` as a transient user unit (`pipeline-<time>`) that survives the
terminal or SSH session and blocks sleep while it runs (`scripts/no-sleep.sh`; where the system
refuses that to a background session, it says so and runs anyway); without linger (`loginctl enable-linger`)
it still stops when the user logs out of every session. Results: `~/.cache/codegraph/pipeline-<time>/`.

Per-machine settings, optional: `~/.config/codegraph/pipeline.env` (or `$CODEGRAPH_PIPELINE_ENV`),
a shell file setting `NIGHTLY_PROJECTS`, `NIGHTLY_WORKERS`, and `PIPELINE_LOAD=no` for a machine
that must not write the database (see "One writer at a time"): its runs build and extract only.
A revision it has extracted is not parsed again (`<state>.extracted` beside the loaded-state
file); a later run with loading on loads that extracted run. An extraction writes `INCOMPLETE`
into its run folder until it finishes; such a folder is never loaded (a load replaces the
project in the database), and if no complete folder is left the revision is extracted again. `PIPELINE_LOAD=no` covers the load
step only: post-run hooks still run, so do not install a hook that writes to the database on
such a machine.

## Try runs

`--dry-run` only walks the steps. `pipeline.sh try` does the work - build, extract, load, the
lifts, boundaries and structure - to see whether a change to codegraph holds up on real source:

- It loads into the **try database** (`TRY_NEO4J_URI` and `TRY_NEO4J_AUTH_COMMAND` in
  `pipeline.env`), never into the main one. `cg-pipeline try-check` refuses the configured
  database, and any database that has something loaded and no `:TryDatabase` node: one database
  can have two addresses, so its content decides. An empty one gets that node. Nothing in a try
  database is kept.
- Its run folders and records are under `~/.cache/codegraph/try/`, so the main records never claim
  a revision that only a try has loaded; `cg-history` keeps its ledger there too, not in the
  permanent one. Every extraction starts afresh (the C++ extractor
  otherwise continues an earlier one, made by other code). The newest two runs per project stay.
- No post-run hooks, queue or baseline.
- `--stage`: `sync` (move the project checkout first), `build` (default), `extract`, or `load`
  (only load the newest extraction: for changes to the loader and the lifts).

Look at the result with `NEO4J_URI` and `NEO4J_AUTH_COMMAND` set to the try database.

## On another machine: `--on HOST`

`pipeline.sh status|sync|refresh|try ... --on HOST` runs the command there over SSH (`HOST` as in
`~/.ssh/config`, key login) and shows each step as it finishes. The run is a transient unit on that
machine: Ctrl-C or a lost connection only stops the display. `--bg` returns at once; `--dry-run`
runs in front. The other machine's own `pipeline.env` applies, and it refuses while another run is
active there.

- `try` **sends this checkout's code as it is now**, uncommitted changes and new files included
  (ignored files are not): a snapshot commit pushed to `refs/pipeline/try` there and checked out in
  `~/.cache/codegraph/try-code`. Neither checkout is touched.
- `status`, `sync` and `refresh` use that machine's own codegraph checkout, expected where the main
  one is here (else set `PIPELINE_REMOTE_REPO`).
- The project sources (FreeCAD, ...) are always that machine's checkouts.

Comparing a try with the main database: the parser is not fully repeatable. Two C++ extractions of
one FreeCAD revision, same code and machine, differed in 336 of 2.09 million distinct records
(2026-12-12; mostly compiler-generated constructors, destructors and assignments that some
translation units report); two machines differed in 517. So small count differences are not a
finding, and not every fact that comes or goes between two runs is a change in the source.

## A page about what is loaded

`uv run scripts/graph-report.py --project freecad --out <file.md>` writes one Markdown page from
read-only queries: node and link counts, control flow by part of the tree, the state with the
most writers, and both sides of each boundary. Queue it to have the page after the night's load.

## Revision time: the ledger

`cg-history` keeps what came and went between a project's runs in
`~/.local/share/codegraph/history/<project>.sqlite` (`$CODEGRAPH_HISTORY` for another folder). Back it
up: it can be filled again only from run folders that still exist. Comparing a run needs the
folder of the run before it, so never delete a project's newest run folder. After a change to an
extractor, the next comparison dates nothing for that language; to keep the dates, extract the
last revision once more with the new code and add that run first.

## Gating results collections (L2 tags)

A job's results (an LLM run, the static rules, a classifier) are a run directory of
`records.jsonl`. Before the view shows them as tags or anything loads them, gate them:

```bash
uv run cg-check-results ~/.cache/codegraph/llm-runs/<run>      # writes <run>/gate.jsonl
```

Each record is checked against its job's LinkML schema (`packages/schema/linkml/jobs/`, closed:
unknown fields are errors) and against the graph: the uid must name a node, and a record judged
at another revision than the loaded one is `stale` (shown and marked, qt-graphkit D26). Rejected
records stay in `records.jsonl` (a run's output is kept as written) and are listed in
`gate.jsonl` with the reasons. A new job adds its schema there first. On 2026-12-11: the static
run passed whole; the prompt-v4 model runs, judged at an older revision, are stale, and Flash's
one unanswered target is rejected.

## Planned

- A writer lock in the database, so that more than one machine may load the main one; then a
  `publish` next to `try`, and a switch for which machine's night timer is on.
