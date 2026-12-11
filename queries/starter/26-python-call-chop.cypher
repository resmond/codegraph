// 26 Python functions on some call path from one function to another (chop over CALLS: what a change between them can touch; schema 0.5)
WITH 'graphkit_core.work_items.materials.Materials.import_file' AS from_id,
     'graphkit_core.versioned.write_exclusive' AS to_id, 'graphkit-core' AS project
MATCH (a:PyFunc {project: project, id: from_id}), (b:PyFunc {project: project, id: to_id})
// forward from a, backward from b, keep what both reach; only resolved calls are edges (docs/schema-guide.md)
CALL apoc.path.subgraphNodes(a, {relationshipFilter: 'CALLS>', labelFilter: '+PyFunc|PyClass'}) YIELD node AS fwd
WITH a, b, collect(fwd) AS forward
CALL apoc.path.subgraphNodes(b, {relationshipFilter: '<CALLS', labelFilter: '+PyFunc|PyClass'}) YIELD node AS bwd
WITH a, b, forward, collect(bwd) AS backward
UNWIND [n IN backward WHERE n IN forward] AS f
OPTIONAL MATCH (f)-[c:CALLS]->(g)
WHERE g IN backward AND g IN forward
RETURN f.id AS function, f = a AS start, f = b AS end, f.file AS file, f.line AS line,
       collect(g.id) AS calls_on_the_way
ORDER BY start DESC, end, size(calls_on_the_way) DESC, function
