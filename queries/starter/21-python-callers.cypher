// 21 Python callers of a function (schema 0.5: calls that resolve inside the project only)
WITH 'Mod.OpenSCAD.importCSG.checkObjShape' AS id, 'freecad' AS project
MATCH (caller {project: project})-[c:CALLS]->(f:PyFunc {project: project, id: id})
RETURN caller.id AS caller, labels(caller)[0] AS kind, c.n AS calls, c.tier AS tier, c.sites AS sites
ORDER BY caller
LIMIT 100
