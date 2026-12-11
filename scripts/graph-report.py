"""A project's loaded graph as a Markdown page: sizes, control flow, state, boundaries.

Read-only Cypher, one table per section, so a morning after a load starts from one page. A
section that fails or is empty says so and the rest go on (exit 1 if any failed).

    uv run scripts/graph-report.py --project freecad --out ~/.cache/codegraph/reports/<name>.md
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from codegraph_store import settings
from neo4j import GraphDatabase

# a symbol's or Python node's part of the tree: src/Mod/Part/App/x.cpp -> Mod/Part
PART = (
    "CASE WHEN {f} STARTS WITH 'src/Mod/' THEN 'Mod/' + split({f}, '/')[2] "
    "ELSE coalesce(split({f}, '/')[1], split({f}, '/')[0]) END"
)

SECTIONS: list[tuple[str, str, str]] = [
    (
        "Nodes",
        "",
        "MATCH (n {project: $p}) RETURN labels(n) AS labels, count(*) AS n "
        "ORDER BY n DESC LIMIT 30",
    ),
    (
        "Links",
        "",
        "MATCH ({project: $p})-[r]->() RETURN type(r) AS link, count(*) AS n ORDER BY n DESC",
    ),
    (
        "Control flow by part of the tree",
        "Functions with basic blocks; no path from the entry gets to an `unreachable` one.",
        "MATCH (b:BasicBlock {project: $p}) MATCH (f {project: $p})-[:CONTAINS]->(b) "
        "WITH " + PART.format(f="f.file") + " AS part, "
        "CASE WHEN f:PyFunc THEN 'Python' ELSE 'C++' END AS lang, f, b "
        "RETURN part, lang, count(DISTINCT f) AS functions, count(b) AS blocks, "
        "sum(CASE WHEN b.reachable = false THEN 1 ELSE 0 END) AS unreachable "
        "ORDER BY blocks DESC LIMIT 40",
    ),
    (
        "State with the most writers: C++",
        "",
        "MATCH (f:Function {project: $p})-[w:WRITES]->(s:Symbol) "
        "RETURN s.qname AS field, count(DISTINCT f) AS writers, sum(w.n) AS writes "
        "ORDER BY writers DESC LIMIT 25",
    ),
    (
        "State with the most writers: Python",
        "",
        "MATCH (f:PyFunc {project: $p})-[w:WRITES]->(s:PyField) "
        "RETURN s.id AS field, count(DISTINCT f) AS writers, sum(w.n) AS writes "
        "ORDER BY writers DESC LIMIT 25",
    ),
    (
        "Boundaries: endpoints and their two sides",
        "",
        "MATCH (b:Boundary)-[:HAS_ENDPOINT]->(e:Endpoint) "
        "RETURN b.id AS boundary, e.scheme AS scheme, e.endpoint_kind AS kind, "
        "count(e) AS endpoints, "
        "sum(CASE WHEN EXISTS { ({project: $p})-[:IMPLEMENTS]->(e) } THEN 1 ELSE 0 END) "
        "AS implemented, "
        "sum(CASE WHEN EXISTS { ({project: $p})-[:USES]->(e) } THEN 1 ELSE 0 END) AS used "
        "ORDER BY boundary, endpoints DESC",
    ),
    (
        "Boundaries: how each side uses them",
        "`exact`: the key is written out; `typed`: the type is inferred; `pattern`: by name.",
        "MATCH (u {project: $p})-[x:USES]->(e:Endpoint) "
        "RETURN CASE WHEN u:Symbol THEN 'C++' ELSE 'Python' END AS from_side, "
        "x.mechanism AS mechanism, e.scheme AS scheme, x.role AS role, x.trust AS trust, "
        "count(x) AS links, sum(x.n) AS sites ORDER BY links DESC",
    ),
    (
        "Python parts and the C++ parts they call (precise links only)",
        "Exact and typed uses, and uses by a name that one endpoint and no Python method has.",
        "MATCH (u:PyFunc {project: $p})-[x:USES]->(e:Endpoint {scheme: 'py'}) "
        "WHERE x.trust IN ['exact', 'typed'] "
        "OR (x.candidates = 1 AND coalesce(x.py_candidates, 0) = 0) "
        "MATCH (c:Function {project: $p})-[im:IMPLEMENTS]->(e) "
        "WHERE NOT coalesce(im.wrapper, false) "
        "WITH " + PART.format(f="u.file") + " AS python, " + PART.format(f="c.file") + " AS cpp, "
        "u, e RETURN python, cpp, count(DISTINCT u) AS functions, count(DISTINCT e) AS api "
        "ORDER BY functions DESC LIMIT 40",
    ),
    (
        "Properties written from both languages",
        "C++ members of a Property type, with Python functions that assign the name.",
        "MATCH (e:Endpoint {scheme: 'fc-prop'})<-[:IMPLEMENTS]-(m:Symbol {project: $p}) "
        "OPTIONAL MATCH (f:Function)-[:WRITES]->(m) "
        "WITH e, count(DISTINCT m) AS members, count(DISTINCT f) AS cpp_writers "
        "OPTIONAL MATCH (u:PyFunc {project: $p})-[:USES {role: 'writes'}]->(e) "
        "WITH e, members, cpp_writers, count(DISTINCT u) AS python_writers "
        "WHERE cpp_writers > 0 AND python_writers > 0 "
        "RETURN e.key AS property, members, cpp_writers, python_writers "
        "ORDER BY python_writers DESC LIMIT 40",
    ),
    (
        "Python that C++ calls back (proxies)",
        "",
        "MATCH (c:Symbol {project: $p})-[:USES]->(e:Endpoint {scheme: 'py-callback'}) "
        "OPTIONAL MATCH (f:PyFunc {project: $p})-[:IMPLEMENTS]->(e) "
        "RETURN e.key AS callback, count(DISTINCT f) AS python_methods "
        "ORDER BY python_methods DESC LIMIT 25",
    ),
    (
        "GUI parts that run Python command strings",
        "",
        "MATCH (g:Symbol {project: $p})-[x:USES {mechanism: 'code-string'}]->(e:Endpoint) "
        "RETURN " + PART.format(f="g.file") + " AS part, count(DISTINCT g) AS functions, "
        "count(DISTINCT e) AS api, sum(x.n) AS uses ORDER BY functions DESC LIMIT 30",
    ),
    (
        "Python that reaches App::DocumentObject::touch",
        "Endpoints whose C++ reaches it within two calls, and their Python callers.",
        "MATCH (t:Function {project: $p, qname: 'App::DocumentObject::touch'}) "
        "MATCH (c:Function)-[:CALLS*0..2]->(t) WITH DISTINCT c "
        "MATCH (c)-[im:IMPLEMENTS]->(e:Endpoint {scheme: 'py'}) "
        "WHERE NOT coalesce(im.wrapper, false) WITH DISTINCT e "
        "OPTIONAL MATCH (u:PyFunc {project: $p})-[x:USES]->(e) "
        "RETURN e.key AS endpoint, count(DISTINCT u) AS python_functions, "
        "count(DISTINCT CASE WHEN x.trust IN ['exact', 'typed'] THEN u END) AS sure "
        "ORDER BY python_functions DESC LIMIT 30",
    ),
]


def _cell(v) -> str:
    if isinstance(v, list):
        v = ", ".join(map(str, v))
    elif isinstance(v, int):
        v = f"{v:,}"
    return str(v).replace("|", "\\|")


def table(rows: list[dict]) -> str:
    keys = list(rows[0])
    out = ["| " + " | ".join(keys) + " |", "|" + "---|" * len(keys)]
    out += ["| " + " | ".join(_cell(r[k]) for k in keys) + " |" for r in rows]
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--project", default="freecad")
    ap.add_argument("--out", required=True)
    settings.add_arguments(ap)
    a = ap.parse_args()
    conn = settings.resolve(a.uri, a.database)
    failed = []
    parts = [f"# {a.project}: what the graph holds", f"Written {time.strftime('%F %H:%M')}."]
    with GraphDatabase.driver(
        conn.uri, auth=conn.credentials(), notifications_min_severity="OFF"
    ) as driver:
        runs = driver.execute_query(
            "MATCH (r:Run) WHERE r.id CONTAINS $p RETURN r.id AS id",
            p=f"-{a.project}-",
            database_=conn.database,
        ).records
        parts.append("Loaded run: " + (", ".join(r["id"] for r in runs) or "none") + ".")
        for title, note, query in SECTIONS:
            parts.append(f"## {title}" + (f"\n\n{note}" if note else ""))
            try:
                rows = [
                    dict(r)
                    for r in driver.execute_query(
                        query, p=a.project, database_=conn.database, routing_="r"
                    ).records
                ]
                parts.append(table(rows) if rows else "No rows.")
            except Exception as exc:  # one bad section must not lose the page
                failed.append(title)
                parts.append(f"Failed: {type(exc).__name__}: {exc}")
    out = Path(a.out).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n\n".join(parts) + "\n")
    print(f"{len(SECTIONS) - len(failed)} of {len(SECTIONS)} sections -> {out}")
    if failed:
        print("failed: " + ", ".join(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
