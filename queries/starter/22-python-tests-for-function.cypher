// 22 Python test code that reaches a function within three calls (schema 0.5). Calls made by
// framework dispatch are not edges: the PLY grammar actions under importCSG.open (e.g. checkObjShape)
// are not reached this way.
WITH 'Mod.OpenSCAD.importCSG.open' AS id, 'freecad' AS project
MATCH p = (t:PyFunc {project: project, test: true})-[:CALLS*1..3]->(f:PyFunc {project: project, id: id})
RETURN t.id AS test, t.file AS file, length(p) AS depth
ORDER BY depth, test
LIMIT 100
