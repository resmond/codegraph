# Streams: one programme's projects, configured outside codegraph

A **stream** is one programme's set of projects, loaded into a graph of its own. codegraph serves
several on one machine. Each stream is configured entirely outside codegraph's package, keeps its
run state in folders of its own, and writes only to its own graph. Code: `codegraph_schema/streams.py`
(configuration, no database) and `codegraph_store/stamp.py` (the stamp and its check).

## Naming the stream

Every command works for one stream, named by `--stream NAME` or `$CODEGRAPH_STREAM`, and refuses
without one: there is no default stream. The night run's timer names it (`codegraph-nightly@<stream>`);
for work by hand, set the variable in the shell or session that runs codegraph.

## The stream's file

`~/.config/codegraph/streams/<stream>.toml` (folder: `$CODEGRAPH_STREAMS`). Relative paths are
read from the file's folder. An unknown section or key is an error.

```toml
[stream]
profiles = "~/work/acme/codegraph/profiles"   # its project profiles (<project>.toml), or
                                              # "package": the ones inside codegraph
record = "~/work/acme/codegraph/stream.yaml"  # its stream record (scan-sources/README.md);
                                              # with "package", scan-sources/streams/<stream>.yaml

[state]
root = "~/.local/state/codegraph/acme"        # default: ~/.local/state/codegraph/<stream>
# runs, work, history, findings: each <root>/<name> unless set here

[neo4j]                                       # the stream's own graph
uri = "bolt://localhost:7688"
database = "neo4j"
auth_command = "pass show acme/neo4j"         # prints the credentials; never a password here

[projects.widget]
root = "~/src/widget"                         # this machine's checkout of a project

[night]                                       # scripts/nightly.sh
projects = ["widget", "gadget"]               # in this order (default: every profile)
hooks = "acme/nightly.d"                      # post-run hooks (default <stream>/nightly.d)
queue = "acme/nightly.queue"                  # queued tasks (default <stream>/nightly.queue)
```

| Folder | Holds |
|---|---|
| `runs` | extracted run folders (regenerable) |
| `work` | the night run's state files and results (`nightly-<date>/`, `nightly-latest`), `pipeline-<time>/`, `nightly.lock`, baselines, load rehearsals, findings output, a try's folders (`try/`) |
| `history` | the history ledgers: **cannot be rebuilt** once the run folders are gone |
| `findings` | the findings ledgers |

`uv run cg-stream show` prints the resolved stream, its folders and its database's stamp;
`cg-stream path <folder>` and `cg-stream projects` are for scripts.
`$CODEGRAPH_RUNS`, `$CODEGRAPH_HISTORY` and `$CODEGRAPH_FINDINGS` still move one folder (a try sets
them); `$CODEGRAPH_STATE_ROOT` moves all of them under one root.

## The stamp: which stream a database belongs to

One database can have two addresses (a tunnel), so the address proves nothing: a node in the
database decides. `(:StreamStamp {stream, instance, stamped, by})`, one per database: the stream,
an optional instance or phase (`main`, `try`), when it was stamped and the codegraph revision that
stamped it.

- Every writing command goes through the writer lock (`lock.writer`), which checks the stamp
  first. A database stamped for another stream is refused, and so is one with no stamp, empty or
  not. A test follows every command's imports and fails when one reaches write Cypher without the
  lock.
- Stamping is a command of its own, never a side effect of a load: `cg-stream stamp [--instance
  NAME]` for an empty database, `--adopt` for one that already holds this stream's facts (look at
  what it holds first).
- `pipeline.sh try` stamps an empty try database as the stream's, instance `try`, and accepts a
  database marked for tries before stamps existed (`:TryDatabase`). It refuses any other.

## The cadcam stream

The programme around cadcam-kg. Its profiles are the ones inside codegraph's package and its
record is `scan-sources/streams/cadcam.yaml`. Its file points its folders at the places codegraph
used before streams, so nothing moved: `runs` and `work` in `~/.cache/codegraph`, `history` and
`findings` in `~/.local/share/codegraph`. Moving them, or moving its profiles out to the programme,
is a later step of its own. Annotations, questions and starter queries are also the cadcam
stream's content; they stay in this repository for now.

The tests run as a `cadcam` stream configured in a temporary folder (`conftest.py`): no test reads
the machine's real stream file or state folders.
