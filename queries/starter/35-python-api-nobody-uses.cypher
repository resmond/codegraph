// 35 Binding methods with no use found in the project: no Python call, no command string. A use
// by a name shared by more than three types, or built at run time, is not linked, so this is a
// list to check and not a list to delete (add-ons and macros use the API too).
WITH 'freecad' AS project
MATCH (:Boundary {id: 'freecad-python-cpp'})-[:HAS_ENDPOINT]->(e:Endpoint {scheme: 'py'})
WHERE e.endpoint_kind IN ['method', 'function'] AND NOT EXISTS { ()-[:USES]->(e) }
WITH split(e.key, '.') AS parts, e
WITH e, parts[-1] AS name, left(e.key, size(e.key) - size(parts[-1]) - 1) AS owner
WHERE NOT name STARTS WITH '__'
OPTIONAL MATCH (o:Endpoint {scheme: 'py'})
  WHERE o.endpoint_kind IN ['method', 'function', 'attribute'] AND o.key ENDS WITH '.' + name
WITH owner, name, count(o) AS same_name
RETURN owner, count(*) AS unused, sum(CASE WHEN same_name <= 3 THEN 1 ELSE 0 END) AS unused_sure,
       collect(name)[0..8] AS examples
ORDER BY unused_sure DESC, owner
LIMIT 100
