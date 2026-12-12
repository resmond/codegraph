// 39 Links that go up a layer in FreeCAD: Base < App < Gui, a module's App < its Gui, core <
// modules. Classes only declared (`class X;`) and aliases repeated in several files are left out:
// the file recorded for them is whichever was parsed first (docs/graph-gaps.md).
WITH 'freecad' AS project
CALL (project) {
  MATCH (a:File {project: project})-[:INCLUDES]->(b:File)
  RETURN a, b, 'INCLUDES' AS kind
  UNION
  MATCH (x:Symbol {project: project})-[r:CALLS|INHERITS|USES_TYPE]->(y:Symbol)
  WHERE NOT y:External AND (x.def OR NOT x:Class) AND (y.def OR NOT y:Class)
    AND NOT (y:Type AND y.locs IS NOT NULL)
  WITH DISTINCT x.file AS af, y.file AS bf, type(r) AS kind, project
  WHERE af <> bf
  MATCH (a:File {project: project, path: af}) MATCH (b:File {project: project, path: bf})
  RETURN a, b, kind
}
WITH a, b, kind
WHERE a.path STARTS WITH 'src/' AND NOT a.external AND NOT a.test AND NOT a.generated
  AND b.path STARTS WITH 'src/' AND NOT b.external AND NOT b.test AND NOT b.generated
WITH a, b, kind, split(a.path, '/') AS p, split(b.path, '/') AS q
WITH a, b, kind, p[1] = 'Mod' AS a_mod, q[1] = 'Mod' AS b_mod,
     CASE WHEN p[1] = 'Mod' THEN p[3] ELSE p[1] END AS la,
     CASE WHEN q[1] = 'Mod' THEN q[3] ELSE q[1] END AS lb
WITH a, b, kind, a_mod, b_mod, {Base: 0, App: 1, Gui: 2, Main: 3} AS height, la, lb
WHERE height[la] < height[lb] OR (NOT a_mod AND b_mod AND height[la] >= 0 AND height[lb] >= 0)
RETURN a.path AS lower, b.path AS higher, collect(kind) AS by
ORDER BY lower, higher
LIMIT 200
