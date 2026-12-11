// 30 Who writes a field, how, and where; and who only reads it (schema 0.7: C++ Field or Python PyField)
WITH 'graphkit_core.rpc.server.SocketServer._clients' AS id, 'graphkit-core' AS project
// C++: MATCH (f:Field {project: 'freecad', qname: 'App::PropertyLink::_pcLink'}) instead of the PyField line
MATCH (f:PyField {project: project, id: id})
OPTIONAL MATCH (w)-[wr:WRITES]->(f) WHERE NOT w:BasicBlock
WITH f, collect({fn: coalesce(w.id, w.qname), ops: wr.ops, at: coalesce(wr.lines, wr.sites)}) AS writers
OPTIONAL MATCH (r)-[:READS]->(f) WHERE NOT r:BasicBlock AND NOT (r)-[:WRITES]->(f)
RETURN f.id AS field, [x IN writers WHERE x.fn IS NOT NULL] AS writers,
       collect(coalesce(r.id, r.qname)) AS readers_only
