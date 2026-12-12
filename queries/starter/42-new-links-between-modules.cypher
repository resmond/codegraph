// 42 Links between modules that came since a day: where modules grow together (cg-history). Count
// them against what was there before: the first such links between two modules matter most.
WITH 'freecad' AS project, '2026-12-01' AS day
MATCH (a:Symbol {project: project})-[r:CALLS|INHERITS|USES_TYPE|REFERENCES]->(b:Symbol)
WHERE r.since_day >= day AND NOT b:External AND a.file <> b.file
  AND (b.def OR NOT b:Class) AND NOT (b:Type AND b.locs IS NOT NULL)  // their file is not their home (39)
MATCH (fa:File {project: project, path: a.file}) MATCH (fb:File {project: project, path: b.file})
WHERE fa.module <> fb.module AND NOT fa.test AND NOT fb.test AND fb.path STARTS WITH 'src/'
RETURN fa.module AS from_module, fb.module AS to_module, count(r) AS new_links,
       collect(DISTINCT r.since)[..5] AS since, collect(DISTINCT a.qname + ' -> ' + b.qname)[..5] AS examples
ORDER BY new_links DESC
LIMIT 60
