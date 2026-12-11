// 34 C++ that goes through Python to reach C++: GUI code that runs a Python command string
// (doCommand, cmdAppObjectArgs, ...), the API names in the string, and the C++ behind them.
// These paths are not CALLS: the call goes through the interpreter.
WITH 'freecad' AS project, 'src/Mod/Sketcher/Gui/' AS folder
MATCH (g:Function {project: project})-[x:USES {mechanism: 'code-string'}]->(e:Endpoint {scheme: 'py'})
WHERE g.file STARTS WITH folder
MATCH (c:Function {project: project})-[im:IMPLEMENTS]->(e) WHERE NOT coalesce(im.wrapper, false)
RETURN e.key AS api, x.role AS role, x.trust AS trust, collect(DISTINCT c.qname)[0..3] AS runs,
       count(DISTINCT g) AS gui_functions, collect(DISTINCT g.qname)[0..3] AS examples
ORDER BY gui_functions DESC, api
LIMIT 100
