// 28 What a function calls on every path, and what only on some (schema 0.6: every_path ignores raising exits, every_exit counts them)
WITH 'graphkit_core.work_items.materials.Materials.add' AS fn, 'graphkit-core' AS project
// a call inside `x and f()`, `f() if c else g()` or a comprehension still counts as on its block's paths (docs/schema-guide.md, known limits)
MATCH (b:BasicBlock {project: project, fn: fn})-[i:INTO]->(e:BasicBlock {key: 'entry'})
WITH e.fn AS callee, collect(b) AS blocks, apoc.coll.flatten(collect(i.lines)) AS lines
RETURN callee,
       any(b IN blocks WHERE b.every_path) AS on_every_path,
       any(b IN blocks WHERE b.every_exit) AS on_every_exit,
       [b IN blocks | b.key] AS blocks, apoc.coll.sort(lines) AS lines
ORDER BY on_every_path DESC, lines[0]
