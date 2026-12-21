---
id: brief-2026-12-21-history-step-null-date
kind: brief
track: T2
status: done
closed_by: codegraph@ac382c7
read_first:
  - questions/in-steps/change-execute.toml
  - questions/in-steps/hangs-together.toml
  - packages/store/src/codegraph_store/check_queries.py
  - packages/store/src/codegraph_store/steps.py
---
# Brief: the history step fails on a file with no last commit date

**Acting repository:** codegraph. Small fix; nothing else waits on another repository first.

## The fault

Both questions in steps have a `history` step that turns a file's last commit time into a date:

```cypher
toString(date(datetime({epochSeconds: toInteger(f.last)}))) AS last
```

When `f.last` is null (a file the history pass has no last commit for), Neo4j refuses the whole query:

```text
Neo.ClientError.Statement.ArgumentError: Cannot construct date time from: NO_VALUE (gql_status 22007)
```

So the question fails for any module that holds such a file. Seen on FreeCAD with
`hangs-together.toml` for `module=Gui`. PartDesign and Part answer, because all their files have a date.

- `questions/in-steps/change-execute.toml`, step `history` (line 133)
- `questions/in-steps/hangs-together.toml`, step `history` (line 82)

## The fix

Return null for the date when there is none, in both steps:

```cypher
CASE WHEN f.last IS NULL THEN null
     ELSE toString(date(datetime({epochSeconds: toInteger(f.last)}))) END AS last
```

A patched copy of `hangs-together.toml` with this change answered for Gui live (10 groups). The step's
`nodes` and `limits` stay as they are. A null `last` is a fact worth one limit line, for example
"A file with no recorded last commit has no date.", if the reader would otherwise take it for a fault.

## Also worth checking

1. Why such files have no `last`. Possible causes: added after the history pass ran, generated, or
   reached only through a rename. If it is a gap in the history pass, add an entry to `docs/graph-gaps.md`;
   the null-safe step is right either way.
2. Whether `cg-check-queries` should run each question for a second example that has such a file,
   so the fault cannot come back unseen. Its examples today are modules whose files all have dates.
3. Other places that build a date from an epoch property without a null guard. None of
   `queries/**/*.cypher` uses `epochSeconds` today.

## Done when

- Both `history` steps are null-safe, and `hangs-together.toml` with `module=Gui` answers live.
- `cg-check-queries` passes.
- The recordings in `questions/in-steps/recorded/` stay as they are. They hold rows, not the Cypher, and
  their modules have no null dates.

## After this

graphkit-core keeps copies of both questions as test data. Once this lands, it re-copies them and drops
the expected-failure mark on its live Gui test.
