---
id: brief-2026-12-16-streams-as-configuration
kind: brief
track: T2
status: done
closed_by: codegraph@15c42a3
read_first:
  - docs/decisions.md
  - docs/running-the-pipeline.md
  - scripts/nightly.sh
  - packages/schema/src/codegraph_schema/projects.py
  - packages/store/src/codegraph_store/settings.py
  - packages/pipeline/src/codegraph_pipeline/cli.py
  - packages/pipeline/tests/test_try_is_apart.py
  - scan-sources/README.md
  - scan-sources/streams/cadcam.yaml
---
# Brief: a stream as configuration (state root, profiles outside the package, identity stamp)

**Acting repository:** codegraph. **Origin:** the owner, 2026-12-16. A second stream (another
programme's projects, loaded into a graph of its own) is ready to start and is waiting on these
capabilities. Today codegraph serves one stream, and that stream's choices are built into it.

## The goal

codegraph can serve several streams on one machine, each configured entirely outside codegraph's
package, each with its own run state and its own graph, and no command can write one stream's
facts into another stream's graph. The existing stream (`cadcam`) keeps working as it does now.

## What exists (check before designing)

- **Streams, as records.** `scan-sources/streams/<stream>.yaml` names a stream's projects; every
  profile belongs to exactly one stream (checked). Its header already expects the profiles to move
  out "to their programme", taking the record with them.
- **Profiles inside the package.** `codegraph_schema/projects.py` loads
  `codegraph_schema/projects/<name>.toml` through `importlib.resources`; `names()` lists them.
  A checkout can be overridden (`CODEGRAPH_<NAME>_ROOT`, or the config file), the profile cannot.
  `codegraph_scan_sources` reads the same folder by path (`PROFILES`).
- **Run state in per-user folders shared by every stream:** `~/.cache/codegraph` (runs, night
  state files, `nightly-latest`, the lock), `~/.local/share/codegraph/history` (the history
  ledgers, which cannot be rebuilt), `~/.config/codegraph/config.toml` (one Neo4j connection).
  `NIGHTLY_WORK`, `CODEGRAPH_RUNS` and `CODEGRAPH_HISTORY` already move most of it, for try runs;
  `test_try_is_apart.py` checks that nothing a try writes stays in the shared folders. This is the
  seed of a state root.
- **One identity check:** `cg-pipeline try-check` marks an empty database with `:TryDatabase` and
  refuses any database that has content and no mark ("one database can have two addresses, so its
  content decides"). Nothing else checks which graph it is writing to. About twenty modules write
  to Neo4j (loader, lifts, annotations overlay, history stamp, structure, scan-sources lineage,
  proposer, questions, results, ...).
- **One connection:** `NEO4J_URI` / `--uri` / the config file's `[neo4j]`; not per stream.

## Work, in this order

1. **A state root per stream.** Design the root and how a command learns its stream: an argument,
   an environment variable, or both, and what a command does without one. Everything a stream's
   runs write goes under its root: run folders, night state, the history ledgers, logs, the lock,
   `nightly-latest`. `NIGHTLY_WORK` and the try layout are the starting point; a try becomes a
   state root of its own rather than a special case, if that holds up.
2. **Profiles and stream records from outside the package.** A stream's configuration folder
   holds its stream record and its profiles; codegraph reads them from there. The folder is named
   by the stream's configuration, not found inside codegraph. `projects.py`, `scan-sources` (its
   `PROFILES`, the stream pages, the profile-belongs-to-one-stream check) and every
   `--project` reader take profiles from it. The `cadcam` stream's profiles may stay where they
   are for now, read the same new way, so that moving them later is a separate decision.
3. **The connection per stream.** Each stream's configuration names its Neo4j URI and how to get
   its credentials (as `NEO4J_AUTH_COMMAND` does today). The port is the deployment's choice, not
   codegraph's: codegraph only reads it.
4. **The identity stamp and its check.** Generalise `:TryDatabase` into a stamp node that says
   which stream (and, optionally, which instance or phase of it) a database belongs to. A command
   that writes checks the stamp first and refuses a database stamped for another stream, and a
   database with content and no stamp. Stamping an empty database is an explicit command, not a
   side effect of a load. The check lives in one place (the store's session setup, say), so that
   a new writing command cannot forget it; a test finds writers that bypass it.
5. **The night run and `pipeline.sh` take a stream.** `scripts/nightly.sh` and `pipeline.sh` run
   one stream per invocation, from its configuration and under its state root.

## Decisions for the owner (ask before building)

1. **Naming the stream:** a required argument, an environment variable, or a default when only
   one stream is configured. The deployment notes ask for "every command names its stream and
   refuses without one".
2. **The `cadcam` stream's existing state:** move its run folders and history ledgers under a new
   root (the ledgers cannot be rebuilt), or point the `cadcam` stream's root at today's folders.
3. **Where a stream's configuration lives,** and whether the `cadcam` profiles move to their
   programme now or later.
4. **Annotations, questions and starter queries:** they are stream content too. Move them with the
   profiles, or leave them for a later brief.
5. **What the stamp holds** beyond the stream: an instance or phase name, a creation time, the
   codegraph revision that stamped it.

## Decided by the owner (2026-12-21)

1. **Naming:** required. Every command takes `--stream` or `$CODEGRAPH_STREAM` and refuses without one.
2. **cadcam's state:** its configuration points at today's folders; nothing moves. Moving later is a separate step,
   with a checked copy.
3. **Configuration:** `~/.config/codegraph/streams/<stream>.toml` names the stream's folders, connection and profiles
   folder. cadcam's profiles stay inside the package for now, read the new way.
4. **Annotations, questions, starter queries:** a later brief; for now they are recorded as cadcam's content.
5. **The stamp** holds the stream, an optional instance or phase name, when it was stamped and the codegraph revision
   that stamped it. Writers check the stream.

Work goes on a branch in a worktree, merged into main only after a try run's counts match the last night run.

## Safety

- `scripts/nightly.sh` runs from this working tree every night. Every change to it, to
  `pipeline.sh` or to how a command finds its state and profiles is tried with `pipeline.sh try`
  before it is committed, and lands in time to be checked before the next night run, or not on
  that day.
- The `cadcam` stream's night run must load the same facts as before: compare a try run's counts
  per project with the last night run's.
- The history ledgers are never moved without a copy checked first.

## Out of scope

Schema growth for new languages and databases; extractors for them; anything about a particular
stream's targets (tests use made-up stream and project names, never a real programme's).

## Done when

1. A stream other than `cadcam`, configured entirely outside codegraph's package (in tests: a
   made-up one), can be extracted and loaded, with all its run state under its own root.
2. Every command that writes to Neo4j refuses a database stamped for another stream and an
   unstamped database with content; a test fails if a writer bypasses the check.
3. The `cadcam` night run is unchanged in what it loads.
4. `docs/running-the-pipeline.md`, `docs/decisions.md` and `scan-sources/README.md` describe
   streams as configuration.
5. The owner's decisions above are recorded in cadcam-kg's decision tree; the matching to-dos are
   closed where they are tracked (cadcam-kg `program/plans/professional-deployment-options.yaml`:
   `state-1`, `tool-2`, `graph-1`, and `graph-2` for codegraph's part).
