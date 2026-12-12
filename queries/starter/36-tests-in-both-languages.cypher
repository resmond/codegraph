// 36 Tests that reach a C++ function, in both languages: C++ tests within two calls, and Python
// tests through the binding endpoints that lead to it within two calls (exact and typed uses).
// Ranked answers, more steps, --diff and run commands: uv run cg-tests-for <name>.
WITH 'App::Document::removeObject' AS qname, 'freecad' AS project
MATCH (f:Function {project: project, qname: qname})
MATCH up = (c:Function)-[:CALLS*0..2]->(f)
WITH c, min(length(up)) AS calls
CALL (c, calls) {
  WITH c, calls WHERE c.test AND c.name IN ['TestBody', 'SetUp']
  RETURN c.qname AS test, 'C++' AS language, '' AS through, c.file AS file
  UNION
  MATCH (c)-[im:IMPLEMENTS]->(e:Endpoint)<-[u:USES]-(t:PyFunc {test: true})
  WHERE NOT coalesce(im.wrapper, false) AND u.trust IN ['exact', 'typed'] AND u.role = 'calls'
  RETURN t.id AS test, 'Python' AS language, e.key AS through, t.file AS file
}
RETURN test, language, through, min(calls) AS calls_in_cpp, file
ORDER BY calls_in_cpp, language, test
LIMIT 100
