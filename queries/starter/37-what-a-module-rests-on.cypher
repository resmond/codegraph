// 37 What a module rests on: its files by how many files use them (cg-structure; a file here is
// a source file with its header, and `lines` counts the lines inside its functions)
WITH 'freecad' AS project, 'Mod/Part' AS module
MATCH (f:File {project: project, module: module})
WHERE f.unit IS NOT NULL
WITH DISTINCT f.unit AS unit, f.users AS users, f.users_outside AS from_other_modules,
     f.unit_lines AS lines, f.cluster AS cluster
RETURN unit, users, from_other_modules, lines, cluster
ORDER BY users DESC, unit
LIMIT 50
