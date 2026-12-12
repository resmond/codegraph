// 41 Classes and functions that came since a day, newest first (cg-history). `since` is the commit,
// or <old>..<new> when one of several commits between two runs began it. Facts without a date
// are not listed: most were there when the record began, for a few the commit is not known.
WITH 'freecad' AS project, '2026-12-01' AS day
MATCH (n:Function|Class|PyFunc|PyClass {project: project})
WHERE n.since_day >= day AND NOT coalesce(n.test, false)
RETURN n.since_day AS day, n.since AS since, coalesce(n.qname, n.id) AS name, n.file AS file
ORDER BY day DESC, file, name
LIMIT 200
