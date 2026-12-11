// 25 Python API that changes FreeCAD's dependency graph, across the Python/C++ boundary: binding
// endpoints whose C++ implementation reaches a mutation primitive within two calls (the
// dag-mutation pilot's primitives), with how many Python functions use each. Wrappers
// (staticCallback_*) are skipped. `pattern` uses are by attribute name; py_candidates = 0 is the
// precise subset (experiments/static-dag).
WITH 'freecad' AS project,
     ['App::DocumentObject::touch', 'App::DocumentObject::purgeTouched',
      'App::DocumentObject::enforceRecompute', 'App::Document::addObject',
      'App::Document::removeObject', 'App::Document::breakDependency',
      'App::PropertyLink::setValue', 'App::PropertyLinkList::setValues'] AS primitives
MATCH (c:Function {project: project})-[im:IMPLEMENTS]->(e:Endpoint)
WHERE NOT coalesce(im.wrapper, false)
MATCH (c)-[:CALLS*0..2]->(p:Function {project: project}) WHERE p.qname IN primitives
WITH project, e, collect(DISTINCT p.qname) AS reaches
OPTIONAL MATCH (u:PyFunc {project: project})-[x:USES]->(e)
RETURN e.key AS endpoint, reaches, count(DISTINCT u) AS python_users,
       sum(CASE WHEN x.trust = 'exact' THEN 1 ELSE 0 END) AS exact_uses,
       sum(CASE WHEN x.trust = 'typed' THEN 1 ELSE 0 END) AS typed_uses,
       sum(CASE WHEN x.trust = 'pattern' AND x.py_candidates = 0 THEN 1 ELSE 0 END) AS precise_pattern_uses
ORDER BY python_users DESC
LIMIT 100
