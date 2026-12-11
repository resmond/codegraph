// 32 Who changes a FreeCAD property, in both languages (boundary freecad-python-cpp): C++ that
// writes the member (WRITES: `Label.setValue(...)` is op `call`), Python that assigns
// `obj.<name>` and C++ that assigns it in a Python command string (USES {role: 'writes'}).
// Python and command uses are by name (`pattern`): the receiver's type is not known.
WITH 'freecad' AS project, 'Label' AS name
MATCH (e:Endpoint {uid: 'ep:fc-prop:' + name})
CALL (e, project) {
  MATCH (m:Symbol {project: project})-[:IMPLEMENTS]->(e)
  MATCH (w:Function)-[x:WRITES]->(m)
  RETURN 'C++' AS side, w.qname AS writer, m.qname AS member, x.n AS n, x.sites[0] AS first
  UNION
  MATCH (u {project: project})-[x:USES {role: 'writes'}]->(e)
  RETURN CASE WHEN u:Symbol THEN 'C++ command string' ELSE 'Python' END AS side,
         coalesce(u.qname, u.id) AS writer, null AS member, x.n AS n, x.evidence[0] AS first
}
RETURN side, writer, member, n, first
ORDER BY side, n DESC, writer
LIMIT 200
