// 44 Who writes a field between two calls in one function: the chop over blocks, then what its calls run (schema 0.7; A and B in different functions: cg-writers-between)
WITH 'App::Document::recompute' AS fn_name, 'App::Document::getDependencyList' AS from_call,
     'App::DocumentObject::isTouched' AS to_call, 'App::DocumentObject::StatusBits' AS field, 'freecad' AS project
// C++ functions by qualified name (Python: PyFunc id, the same as a block's fn); overloads give several
// (:Symbol, whose qname is indexed; :Function alone is not)
MATCH (f:Symbol:Function {project: project, qname: fn_name}), (fa:Symbol:Function {project: project, qname: from_call}),
      (fb:Symbol:Function {project: project, qname: to_call})
MATCH (a:BasicBlock {project: project, fn: f.usr})-[:INTO]->(:BasicBlock {fn: fa.usr, key: 'entry'})
MATCH (b:BasicBlock {project: project, fn: f.usr})-[:INTO]->(:BasicBlock {fn: fb.usr, key: 'entry'})
// chop: forward from a, backward from b, keep what both reach (block granularity: both blocks whole)
CALL apoc.path.subgraphNodes(a, {relationshipFilter: 'NEXT>'}) YIELD node AS fwd
WITH project, field, b, collect(fwd) AS forward
CALL apoc.path.subgraphNodes(b, {relationshipFilter: '<NEXT'}) YIELD node AS bwd
WITH project, field, forward, collect(bwd) AS backward
WITH project, field, apoc.coll.toSet([n IN backward WHERE n IN forward]) AS chop
// everything the chop's calls can run (whole functions, as query 27)
CALL (chop) {
  UNWIND chop AS blk
  MATCH (blk)-[:INTO]->(e:BasicBlock)
  CALL apoc.path.subgraphNodes(e, {relationshipFilter: 'NEXT>|INTO>'}) YIELD node
  RETURN collect(DISTINCT node.fn) AS deeper
}
// writes in the chop's own blocks, and by the functions its calls run; limits: docs/code-paths.md
MATCH (x:Symbol {project: project, qname: field}) WHERE x:Field OR x:Variable
MATCH (w)-[wr:WRITES]->(x)
WHERE (w:BasicBlock AND w IN chop) OR (w:Function AND w.usr IN deeper)
RETURN coalesce(w.qname, w.fn) AS writer, w:BasicBlock AS in_the_chop, wr.ops AS ops, wr.sites AS sites
ORDER BY in_the_chop DESC, writer
