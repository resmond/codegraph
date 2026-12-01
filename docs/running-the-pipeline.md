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

## Planned: one entry point for full and partial runs

Not built yet; the stages already exist inside `nightly.sh` and would be wrapped, not duplicated:

- `pipeline status` - revision of every project checkout, last run per project and stage, disk use.
- `pipeline sync [project...]` - fast-forward checkouts (clean and on their branch only).
- `pipeline refresh full` - sync, build, extract, load and post-run steps for all projects.
- `pipeline refresh <project> [--stage build|extract|load]` - one project from a given stage,
  e.g. reload without re-parsing.
- `pipeline --on <host> ...` - run on another machine over SSH as a transient systemd unit that
  survives the SSH session and blocks sleep, with logs fetched back.
