// 06 Class ancestors (base classes, up to 6 levels) as a graph
WITH 'PartDesign::Pad' AS cls, 'freecad' AS project
MATCH p = (c:Class {project: project, qname: cls})-[:INHERITS*1..6]->(:Symbol)
WHERE c.def
RETURN p
