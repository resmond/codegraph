// 33 Python that FreeCAD's C++ calls back by name: the methods of feature and view-provider
// proxies (boundary freecad-python-cpp, scheme py-callback). Who calls `execute`, and which
// Python classes have one. `pattern` implementations: the class could be either kind of proxy.
WITH 'freecad' AS project
MATCH (c:Function {project: project})-[:USES]->(e:Endpoint {scheme: 'py-callback'})
OPTIONAL MATCH (p:PyFunc {project: project})-[i:IMPLEMENTS]->(e)
RETURN e.key AS callback, c.qname AS called_from, count(p) AS python_methods,
       collect(p.id)[0..5] AS examples
ORDER BY python_methods DESC, callback
LIMIT 100
