// 31 Does a function, on every valid path, call at least one of these? (schema 0.7: no path from entry to exit avoids their blocks; raising exits and argument-check returns do not count)
WITH 'graphkit_core.work_items.materials.Materials.add' AS fn,
     ['graphkit_core.versioned.write_exclusive', 'graphkit_core.versioned.write_exclusive_bytes'] AS calls,
     'graphkit-core' AS project
// C++ (functions under the profile's [flow] cpp_paths): fn is the USR, calls are callee USRs
MATCH (entry:BasicBlock {project: project, fn: fn, key: 'entry'}), (exit:BasicBlock {project: project, fn: fn, key: 'exit'})
OPTIONAL MATCH (b:BasicBlock {project: project, fn: fn})-[i:INTO]->(e:BasicBlock {key: 'entry'}) WHERE e.fn IN calls
WITH entry, exit, collect(DISTINCT b) AS doing, collect(DISTINCT e.fn) AS found, calls
// SHORTEST is breadth first, so loops do not blow the search up; one path is a counterexample
OPTIONAL MATCH p = SHORTEST 1 (entry) ((x)-[n:NEXT WHERE NOT n.kind IN ['raise', 'guard']]->(y) WHERE NOT y IN doing)+ (exit)
RETURN found, [c IN calls WHERE NOT c IN found] AS not_called, p IS NULL AS on_every_valid_path,
       [x IN nodes(p) | x.key] AS a_path_without_them
