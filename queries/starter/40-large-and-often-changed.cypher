// 40 Hot spots: large files that change often (lines x commits). Checked on FreeCAD's history
// (2026-12-11): the first 100 took 16 to 19% of later fixing commits, against 3% for any 100 and
// about the same for size alone; how many files use a file says little about it (9 to 10%).
WITH 'freecad' AS project
MATCH (f:File {project: project})
WHERE f.unit IS NOT NULL
WITH f.unit AS unit, f.module AS module, f.unit_lines AS lines, max(f.commits) AS commits,
     f.users AS users
WHERE commits IS NOT NULL
RETURN unit, module, lines, commits, users, lines * commits AS score
ORDER BY score DESC, unit
LIMIT 50
