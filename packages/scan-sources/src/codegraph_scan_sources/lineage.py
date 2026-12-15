"""Lineage: where each kind of fact in the graph comes from, and what the parse could not see.

Read from the scan-sources records and the fact schema, nothing else:

- a **fact kind** is a fact-schema class or slot that the graph stores (``neo4j_label`` or
  ``neo4j_rel``). A relationship name alone does not say which kind it is (CALLS is ``calls`` from
  a C++ Function and ``py_calls`` from Python), so a kind keeps its domain and range as the
  graph's labels;
- a **tool element** is something an outside tool gives back that codegraph consumes; it feeds the
  fact kinds its record's ``maps_to`` names;
- a **tool option** is something the tool offers to set, with its status (chosen, declined,
  unreviewed): what we did not look at is part of the lineage;
- a **build option** is one project's configure choice that decides what is compiled, hence
  parsed (the stream records' ``builds``);
- a project **uses** a tool when its profile gives any of the tool's stream keys a value (an
  empty one, such as ``build.command = ""``, does not count).

``model()`` is the one reading; ``render_page()`` writes ``scan-sources/lineage.md`` from it (the
reverse index: graph name to tool elements to limits), and ``cg-scan-sources load`` writes it to
the graph after the loads (``neo4j_io``-style, in one transaction, under the writer lock).
"""

from __future__ import annotations

import yaml

from . import FACTS, RECORDS, STREAMS, load, profile_comments, profile_value

# What load() creates; must be active in packages/schema/linkml/code_analysis.yaml (tested).
WRITES_LABELS = {"ParseTool", "ToolElement", "ToolOption", "FactKind", "BuildOption"}
WRITES_RELS = {"OFFERS", "HAS_OPTION", "FEEDS", "PARSED_WITH", "BUILT_WITH", "LIMITS"}


def _fact_kinds() -> dict[str, dict]:
    schema = yaml.safe_load(FACTS.read_text())
    classes = schema.get("classes") or {}

    def label(cls: str | None) -> str | None:
        a = ((classes.get(cls) or {}).get("annotations") or {}) if cls else {}
        return a.get("neo4j_label")

    kinds: dict[str, dict] = {}
    for name, d in classes.items():
        a = (d or {}).get("annotations") or {}
        if "neo4j_label" in a and a.get("status", "active") != "planned":
            kinds[f"code:{name}"] = {
                "id": f"code:{name}",
                "name": name,
                "element": "class",
                "neo4j": a["neo4j_label"],
                "description": " ".join(str((d or {}).get("description") or "").split()) or None,
            }
    for name, d in (schema.get("slots") or {}).items():
        a = (d or {}).get("annotations") or {}
        if "neo4j_rel" in a and a.get("status", "active") != "planned":
            kinds[f"code:{name}"] = {
                "id": f"code:{name}",
                "name": name,
                "element": "slot",
                "neo4j": a["neo4j_rel"],
                "domain": label((d or {}).get("domain")),
                "range": label((d or {}).get("range")),
                "rel_props": a.get("neo4j_rel_props"),
                "description": " ".join(str((d or {}).get("description") or "").split()) or None,
            }
    return kinds


# The profile's keys that leave code out of the parse, with what each leaves out. They become build
# options of the project's run, beside the stream record's, so the lineage holds every limit.
PROFILE_SKIPS = {
    "cpp.skip_tu": (
        "Translation units whose path contains one of these",
        "Whole translation units at these paths are not parsed.",
    ),
    "cpp.skip_tu_names": (
        "Translation units whose file name starts with one of these",
        "These translation units (generated code) are not parsed.",
    ),
    "cpp.exclude": (
        "Paths inside the project's own directories that are not its own code",
        "Code at these paths is not parsed as the project's own: "
        "calls into it become external symbols.",
    ),
    "python.exclude": (
        "Python paths left out of the project's files",
        "Python files at these paths are not parsed.",
    ),
}


def profile_skips(project: str, stream: str) -> list[dict]:
    """The profile's skips for one project, as build options (only keys it sets non-empty)."""
    comments = profile_comments(project)
    out = []
    for key, (meaning, note) in PROFILE_SKIPS.items():
        v = profile_value(project, key)
        if v in (None, "", []):
            continue
        out.append(
            {
                "id": f"{project}:profile-{key.replace('.', '-').replace('_', '-')}",
                "project": project,
                "stream": stream,
                "name": key,
                "status": "chosen",
                "ours": ", ".join(v) if isinstance(v, list) else str(v),
                "meaning": meaning,
                "reason": comments.get(key),
                "note": note,
                "producer": "the project's profile",
            }
        )
    return out


def model() -> dict:
    """Tools, the elements they give back that we consume, their options, the fact kinds,
    the builds' options and which project uses which tool."""
    kinds = _fact_kinds()
    tools: dict[str, dict] = {}
    elements, options, feeds = [], [], []
    for p in sorted(RECORDS.glob("*.output.yaml")):
        doc = load(p)
        t = tools.setdefault(doc["tool"], {"id": doc["tool"]})
        t.update(
            version=doc["version"], as_of_output=doc["as_of"], used_by=doc.get("used_by") or []
        )
        for g in doc["groups"]:
            for e in g["elements"]:
                if not (e.get("consumed") or e.get("maps_to")):
                    continue
                eid = f"{doc['tool']}:{g['id']}:{e['name']}"
                elements.append(
                    {
                        "id": eid,
                        "tool": doc["tool"],
                        "group": g["id"],
                        "name": e["name"],
                        "c_name": e.get("c_name"),
                        "doc": e.get("doc"),
                        "use": e.get("use"),
                        "consumed": bool(e.get("consumed")),
                        "note": e.get("note"),
                    }
                )
                feeds += [{"element": eid, "kind": k} for k in e.get("maps_to") or [] if k in kinds]
    keys: dict[str, list[str]] = {}
    for p in sorted(RECORDS.glob("*.config.yaml")):
        doc = load(p)
        t = tools.setdefault(doc["tool"], {"id": doc["tool"]})
        t.update(
            title=doc["title"].split(" - ")[0].replace(" configuration", ""), as_of=doc["as_of"]
        )
        t.setdefault("version", doc["version"])
        keys[doc["tool"]] = [k["key"] for k in (doc.get("stream_keys") or {}).get("keys", [])]
        for g in doc["groups"]:
            for o in g["options"]:
                options.append(
                    {
                        "id": f"{doc['tool']}:{g['id']}:{o['id']}",
                        "tool": doc["tool"],
                        "group": g["id"],
                        "name": o["name"],
                        "status": o["status"],
                        "ours": o.get("ours"),
                        "default": o.get("default"),
                        "meaning": " ".join(str(o.get("meaning") or "").split()) or None,
                        "reason": o.get("reason"),
                        "note": o.get("note"),
                    }
                )
    builds, uses = [], {}
    for p in sorted(STREAMS.glob("*.yaml")):
        doc = load(p)
        for project in doc["projects"]:
            uses[project] = sorted(
                t
                for t, ks in keys.items()
                if any(profile_value(project, k) not in (None, "", []) for k in ks)
            )
            builds += profile_skips(project, doc["stream"])
        for b in doc.get("builds") or []:
            for o in b.get("options") or []:
                builds.append(
                    {
                        "id": f"{b['project']}:{o['id']}",
                        "project": b["project"],
                        "stream": doc["stream"],
                        "name": o["name"],
                        "status": o["status"],
                        "ours": o.get("ours"),
                        "meaning": o.get("meaning"),
                        "reason": o.get("reason"),
                        "note": o.get("note"),
                        "producer": b["producer"],
                    }
                )
    # Which tools a build option limits: a profile skip, the tools that read its key; a configure
    # option of the build record, the tools that read the compile database (`cpp.build`).
    for b in builds:
        key = b["name"] if b["producer"] == "the project's profile" else "cpp.build"
        b["limits"] = sorted(t for t, ks in keys.items() if key in ks)
    fed = {f["kind"] for f in feeds}
    for k in kinds.values():
        k["fed"] = k["id"] in fed
    return {
        "tools": sorted(tools.values(), key=lambda t: t["id"]),
        "elements": elements,
        "options": options,
        "kinds": sorted(kinds.values(), key=lambda k: (k["neo4j"], k["id"])),
        "feeds": feeds,
        "builds": builds,
        "uses": uses,
    }


def _cell(v) -> str:
    return " ".join(str(v if v is not None else "").split()).replace("|", "\\|")


def render_page(m: dict | None = None) -> str:
    """The reverse index: for each kind of fact in the graph, what feeds it, and each project's
    limits. Generated; never edit."""
    m = m or model()
    by_kind: dict[str, list[dict]] = {}
    els = {e["id"]: e for e in m["elements"]}
    for f in m["feeds"]:
        by_kind.setdefault(f["kind"], []).append(els[f["element"]])
    out = [
        "# Lineage: where each kind of fact comes from",
        "",
        "<!-- Generated from the scan-sources records and the fact schema by "
        "`uv run cg-scan-sources render`. Do not edit. -->",
        "",
        "For each kind of fact the graph stores, the fact-schema element behind it and the",
        "outside tools' elements that feed it, with their documented meaning; then what each",
        "project's build leaves out. The same is written to the graph after the night run's loads",
        "(`cg-scan-sources load`: `:FactKind`, `:ToolElement`, `:ParseTool`, `:ToolOption`,",
        "`:BuildOption`). A relationship name alone is not a kind: CALLS is `calls` from a C++",
        "Function and `py_calls` from Python, told apart by the labels at its ends.",
        "",
        "## Tools",
        "",
        "| Tool | Version | Options: chosen / declined / unreviewed | Elements consumed |",
        "|---|---|---|---|",
    ]
    for t in m["tools"]:
        st = [o["status"] for o in m["options"] if o["tool"] == t["id"]]
        n = sum(1 for e in m["elements"] if e["tool"] == t["id"] and e["consumed"])
        out.append(
            f"| {t['id']} | {_cell(t.get('version'))} | {st.count('chosen')} / "
            f"{st.count('declined')} / {st.count('unreviewed')} | {n} |"
        )
    out += ["", "Projects and the tools they use (from the profiles' stream keys):", ""]
    out += [f"- `{p}`: {', '.join(ts) or 'none'}" for p, ts in sorted(m["uses"].items())]
    out += [
        "",
        "## Kinds of fact fed by an outside tool",
        "",
        "| In the graph | Fact schema | Fed by |",
        "|---|---|---|",
    ]
    for k in m["kinds"]:
        if not k["fed"]:
            continue
        where = (
            f"({k['domain']})-[:{k['neo4j']}]->({k['range']})"
            if k["element"] == "slot"
            else f":{k['neo4j']}"
        )
        fed = "; ".join(
            f"{e['tool']} `{e['name']}`" + (f": {_cell(e['doc'])}" if e.get("doc") else "")
            for e in by_kind[k["id"]]
        )
        out.append(f"| `{where}` | `{k['id']}` | {fed} |")
    out += [
        "",
        "## Kinds of fact no outside tool feeds",
        "",
        "Made by codegraph's own stages (lift, structure, history, annotations) or not mapped yet.",
        "",
    ]
    out.append(", ".join(f"`{k['neo4j']}` (`{k['id']}`)" for k in m["kinds"] if not k["fed"]))
    out += ["", "## What each build leaves out", ""]
    for project in sorted({b["project"] for b in m["builds"]}):
        out += [f"### {project}", ""]
        for b in m["builds"]:
            if b["project"] == project and (b.get("note") or b["status"] != "chosen"):
                out.append(
                    f"- `{_cell(b['name'])}` ({b['status']}, {_cell(b.get('ours'))})"
                    + (f": {_cell(b['note'])}" if b.get("note") else "")
                )
        out.append("")
    return "\n".join(out).rstrip() + "\n"


PAGE = RECORDS / "lineage.md"
