// 20 Override chain of a method up to the base declaration, as a graph
WITH 'PartDesign::Pad::execute' AS qname, 'freecad' AS project
MATCH p = (m:Function {project: project, qname: qname})-[:OVERRIDES*1..6]->(:Symbol)
RETURN p
