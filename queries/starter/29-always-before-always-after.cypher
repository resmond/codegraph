// 29 Is one call always before another in a function, and always followed by it? (schema 0.6: doms / pdoms of the blocks holding the calls)
WITH 'graphkit_core.work_items.materials.Materials.add' AS fn, 'graphkit-core' AS project,
     [['graphkit_core.work_items.materials.check_format', 'graphkit_core.versioned.unique_id'],
      ['graphkit_core.work_items.materials.Materials.ensure_gitignore', 'graphkit_core.versioned.write_new'],
      ['graphkit_core.versioned.unique_id', 'graphkit_core.versioned.write_new']] AS pairs
UNWIND pairs AS pair
MATCH (a:BasicBlock {project: project, fn: fn})-[ia:INTO]->(:BasicBlock {project: project, fn: pair[0], key: 'entry'})
MATCH (b:BasicBlock {project: project, fn: fn})-[ib:INTO]->(:BasicBlock {project: project, fn: pair[1], key: 'entry'})
// within one block, line order decides; "after" counts normal exits only (a raise can still cut in)
WITH pair, a, b, a = b AND apoc.coll.max(ia.lines) < apoc.coll.min(ib.lines) AS same_block_in_order
WITH pair, collect(a.key IN b.doms OR same_block_in_order) AS before, collect(b.key IN a.pdoms OR same_block_in_order) AS after
RETURN pair[0] AS first, pair[1] AS then,
       all(x IN before WHERE x) AS always_before, all(x IN after WHERE x) AS always_followed_by
