// 24 Which of LinuxCNC's C/C++ Python API a part of its Python uses (boundary
// linuxcnc-python-c), and the C/C++ behind each name. `pattern` uses are calls by attribute name
// (`s.poll()`): `candidates` endpoints share the name, `py_candidates` Python methods too.
// A PyMemberDef attribute is implemented by a status-structure field (`path`).
WITH 'linuxcnc' AS project, 'qtvcp' AS prefix
MATCH (u:PyFunc {project: project})-[x:USES]->(e:Endpoint)<-[:HAS_ENDPOINT]-(:Boundary {id: 'linuxcnc-python-c'})
WHERE u.id STARTS WITH prefix
OPTIONAL MATCH (c:Symbol {project: project})-[i:IMPLEMENTS]->(e)
RETURN e.key AS api, x.trust AS trust, count(DISTINCT u) AS users,
       collect(DISTINCT coalesce(c.qname, c.name))[0..3] AS implemented_by,
       collect(DISTINCT i.path)[0..3] AS fields
ORDER BY users DESC
LIMIT 100
