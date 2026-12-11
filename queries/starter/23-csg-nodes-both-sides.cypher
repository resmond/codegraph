// 23 The CSG format between FreeCAD and OpenSCAD (boundary freecad-openscad): for each node,
// who writes it in OpenSCAD, which importCSG handler reads it, and the FreeCAD types it becomes.
// An empty freecad_reads is a node FreeCAD cannot import; an empty openscad_writes, one
// OpenSCAD no longer writes. Only direct addObject("...") calls count for `becomes`.
WITH 'freecad' AS project, 'openscad' AS other
MATCH (:Boundary {id: 'freecad-openscad'})-[:HAS_ENDPOINT]->(e:Endpoint {scheme: 'csg-node'})
OPTIONAL MATCH (w:Function {project: other})-[:USES {role: 'emits'}]->(e)
OPTIONAL MATCH (r:PyFunc {project: project})-[u:USES {role: 'parses'}]->(e)
OPTIONAL MATCH (t:DocumentObjectType) WHERE t.type_name IN u.creates
RETURN e.key AS node, collect(DISTINCT w.qname) AS openscad_writes,
       collect(DISTINCT r.name) AS freecad_reads, collect(DISTINCT t.type_name) AS becomes
ORDER BY node
LIMIT 200
