// 43 Who makes objects of a FreeCAD type, by the type's name: Python, C++, and Python commands in
// strings (how: command). Names held in variables are not seen.
WITH 'Part::Box' AS type
MATCH (c)-[r:CREATES]->(:DocumentObjectType {type_name: type})
RETURN coalesce(c.qname, c.id) AS creator, labels(c)[0] AS kind, coalesce(c.test, false) AS test,
       r.how AS how, r.n AS n, r.sites[0] AS first
ORDER BY test, creator
LIMIT 100
