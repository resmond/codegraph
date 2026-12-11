// 27 Trace-points that can be reached between two calls in a function, and in what those calls lead to (schema 0.6, chop over NEXT then INTO)
WITH 'graphkit_core.work_items.materials.Materials.add' AS fn,
     'graphkit_core.work_items.materials.check_format' AS from_call,
     'graphkit_core.versioned.write_new' AS to_call, 'graphkit-core' AS project
// block granularity: a trace-point in the same block as from_call counts even if it sits just before it
// the blocks holding the two calls (a call in a loop or in two branches gives several)
MATCH (a:BasicBlock {project: project, fn: fn})-[:INTO]->(:BasicBlock {project: project, fn: from_call, key: 'entry'})
MATCH (b:BasicBlock {project: project, fn: fn})-[:INTO]->(:BasicBlock {project: project, fn: to_call, key: 'entry'})
// chop: forward from a, backward from b, keep what both reach (both ends included)
CALL apoc.path.subgraphNodes(a, {relationshipFilter: 'NEXT>'}) YIELD node AS fwd
WITH project, fn, b, collect(fwd) AS forward
CALL apoc.path.subgraphNodes(b, {relationshipFilter: '<NEXT'}) YIELD node AS bwd
WITH project, fn, forward, collect(bwd) AS backward
UNWIND [n IN backward WHERE n IN forward] AS blk
// the chop's own blocks, then everything the calls made there can run (INTO, then NEXT and INTO again)
OPTIONAL MATCH (blk)-[:INTO]->(callee:BasicBlock)
WITH project, fn, collect(DISTINCT blk) AS chop, collect(DISTINCT callee) AS entries
CALL (entries) {
  UNWIND entries AS e
  CALL apoc.path.subgraphNodes(e, {relationshipFilter: 'NEXT>|INTO>'}) YIELD node
  RETURN collect(DISTINCT node) AS deeper
}
UNWIND chop + deeper AS blk
MATCH (t:TracePoint)-[:AT]->(blk)
RETURN DISTINCT t.address AS trace_point, blk.fn = fn AS in_function, blk.key AS block, t.anchor_line AS line,
       blk.every_path AS on_every_path, t.note AS note
ORDER BY in_function DESC, line
