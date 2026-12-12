// 38 Files of a module that belong together, by the links between them (cg-structure). A hint, not
// a fact: `stability` is the share of pairs another run groups too, and below 0.7 (Gui, TechDraw)
// the groups should not be called parts of the module. Ids change at every load: never keep one.
WITH 'freecad' AS project, 'Mod/Part' AS module
MATCH (c:Cluster {project: project, module: module})
MATCH (f:File {project: project, module: module}) WHERE f.cluster = c.id
WITH c, f.unit AS unit, max(f.users) AS users
ORDER BY users DESC, unit
RETURN c.id AS cluster, c.stability AS stability, c.stability >= 0.7 AS usable, c.size AS size,
       c.top AS most_used, collect(unit)[..25] AS files
ORDER BY size DESC, cluster
LIMIT 40
